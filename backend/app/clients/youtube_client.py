from datetime import datetime, timedelta
from typing import List, Optional, Tuple

import httpx
import isodate

from app.models import Playlist, SessionData, Track, NormalizedTrack
from app.utils.normalization import normalize_text, extract_artist_title
from config import settings
from db.mongo import get_db


YOUTUBE_API_BASE = "https://www.googleapis.com/youtube/v3"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"


class YouTubeClient:
    def __init__(self, session: SessionData):
        self.session = session

    async def _save_session(self) -> None:
        db = get_db()
        await db.sessions.update_one(
            {"session_id": self.session.session_id},
            {"$set": self.session.model_dump()},
            upsert=True,
        )

    async def _refresh_token_if_needed(self) -> None:
        if not self.session.google_access_token:
            return

        expires_at = self.session.google_expires_at
        if expires_at:
            # Normalise to naive UTC to avoid naive/aware comparison issues.
            if expires_at.tzinfo is not None:
                expires_at = expires_at.replace(tzinfo=None)
                self.session.google_expires_at = expires_at
            if expires_at > datetime.utcnow() + timedelta(seconds=30):
                return

        if not self.session.google_refresh_token:
            self.session.google_access_token = None
            await self._save_session()
            return

        data = {
            "grant_type": "refresh_token",
            "refresh_token": self.session.google_refresh_token,
            "client_id": settings.GOOGLE_CLIENT_ID,
            "client_secret": settings.GOOGLE_CLIENT_SECRET,
        }

        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(GOOGLE_TOKEN_URL, data=data)
            resp.raise_for_status()
            token_data = resp.json()

        self.session.google_access_token = token_data.get("access_token")
        expires_in = token_data.get("expires_in", 3600)
        self.session.google_expires_at = datetime.utcnow() + timedelta(
            seconds=expires_in - 30
        )
        refresh_token: Optional[str] = token_data.get("refresh_token")
        if refresh_token:
            self.session.google_refresh_token = refresh_token

        await self._save_session()

    async def _auth_headers(self) -> dict:
        await self._refresh_token_if_needed()
        if not self.session.google_access_token:
            raise RuntimeError("Google/YouTube access token is missing or expired. Please re-authenticate.")
        return {"Authorization": f"Bearer {self.session.google_access_token}"}

    async def get_channel(self) -> Optional[dict]:
        headers = await self._auth_headers()
        params = {"part": "snippet", "mine": "true"}
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(f"{YOUTUBE_API_BASE}/channels", headers=headers, params=params)
            resp.raise_for_status()
            data = resp.json()
            items = data.get("items") or []
            return items[0] if items else None

    async def list_playlists(self) -> List[Playlist]:
        """List the current user's YouTube playlists."""

        headers = await self._auth_headers()
        playlists: List[Playlist] = []
        params = {"part": "snippet", "mine": "true", "maxResults": 50}
        next_page_token: Optional[str] = None

        async with httpx.AsyncClient(timeout=10) as client:
            while True:
                if next_page_token:
                    params["pageToken"] = next_page_token
                resp = await client.get(f"{YOUTUBE_API_BASE}/playlists", headers=headers, params=params)
                resp.raise_for_status()
                data = resp.json()

                for item in data.get("items", []):
                    snippet = item.get("snippet") or {}
                    playlists.append(
                        Playlist(
                            id=item["id"],
                            name=snippet.get("title", ""),
                            description=snippet.get("description") or None,
                            platform="youtube",
                            platform_id=item.get("id"),
                            external_url=f"https://www.youtube.com/playlist?list={item['id']}",
                        )
                    )

                next_page_token = data.get("nextPageToken")
                if not next_page_token:
                    break

        return playlists

    async def create_playlist(self, title: str, description: str = "") -> Tuple[str, str]:
        headers = await self._auth_headers()
        body = {
            "snippet": {"title": title, "description": description},
            "status": {"privacyStatus": "private"},
        }
        params = {"part": "snippet,status"}
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{YOUTUBE_API_BASE}/playlists",
                headers=headers,
                params=params,
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()

        playlist_id = data["id"]
        url = f"https://www.youtube.com/playlist?list={playlist_id}"
        return playlist_id, url

    async def add_video_to_playlist(self, playlist_id: str, video_id: str) -> None:
        headers = await self._auth_headers()
        params = {"part": "snippet"}
        body = {
            "snippet": {
                "playlistId": playlist_id,
                "resourceId": {"kind": "youtube#video", "videoId": video_id},
            }
        }
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{YOUTUBE_API_BASE}/playlistItems",
                headers=headers,
                params=params,
                json=body,
            )
            if resp.status_code == 409:
                # Video already in playlist or conflict - skip it
                print(f"YouTube add_video_to_playlist warning: Skipping video {video_id} (already in playlist or conflict)")
                return
            else:
                resp.raise_for_status()

    async def search_videos_for_track(self, normalized: NormalizedTrack) -> List[dict]:
        """Search for YouTube videos matching a normalized track.
        
        Returns empty list on errors to prevent transfer failures.
        """
        try:
            headers = await self._auth_headers()
            
            # Build query - require at least title
            if not normalized.title or not normalized.title.strip():
                return []
                
            query_parts = [normalized.title]
            if normalized.primary_artist:
                query_parts.append(normalized.primary_artist)
            
            query = " ".join(query_parts).strip()
            if not query:
                return []

            # 1. Search for video IDs
            params = {
                "part": "snippet",
                "q": query,
                "type": "video",
                "maxResults": 10,
                "videoCategoryId": "10",  # Music category
            }
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(f"{YOUTUBE_API_BASE}/search", headers=headers, params=params)
                resp.raise_for_status()
                search_data = resp.json()

            video_ids = [item["id"]["videoId"] for item in search_data.get("items", []) if "id" in item and "videoId" in item["id"]]
            if not video_ids:
                return []

            # 2. Get details (duration) for found videos
            videos: List[dict] = []
            details_params = {
                "part": "snippet,contentDetails",
                "id": ",".join(video_ids)
            }
            
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(f"{YOUTUBE_API_BASE}/videos", headers=headers, params=details_params)
                resp.raise_for_status()
                details_data = resp.json()

            for item in details_data.get("items", []):
                if "id" not in item:
                    continue
                    
                snippet = item.get("snippet") or {}
                content_details = item.get("contentDetails") or {}
                
                # Parse duration from ISO 8601 (e.g. PT3M45S) to ms
                iso_duration = content_details.get("duration")
                duration_ms = None
                if iso_duration:
                    try:
                        delta = isodate.parse_duration(iso_duration)
                        duration_ms = int(delta.total_seconds() * 1000)
                    except Exception:
                        # If duration parsing fails, continue without duration
                        duration_ms = None
                
                # Try to extract artist/title from video title
                video_title = snippet.get("title", "")
                extracted_artist, extracted_title = extract_artist_title(video_title)
                
                videos.append(
                    {
                        "video_id": item["id"],
                        "title": video_title,
                        "primary_artist": extracted_artist,
                        "extracted_title": extracted_title,
                        "album": None,
                        "duration_ms": duration_ms,
                        "channel_title": snippet.get("channelTitle"),
                    }
                )

            return videos
        except httpx.HTTPError as e:
            # Log and return empty list on HTTP errors
            print(f"YouTube API HTTP error during search: {e}")
            return []
        except Exception as e:
            # Catch-all for any other errors
            print(f"Unexpected error during YouTube search: {e}")
            return []

    async def get_playlist_with_tracks(self, playlist_id: str) -> Tuple[Playlist, List[Track]]:
        """Return playlist metadata and tracks for a YouTube playlist."""

        headers = await self._auth_headers()
        # Playlist metadata
        params_playlist = {"part": "snippet", "id": playlist_id}
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(
                f"{YOUTUBE_API_BASE}/playlists",
                headers=headers,
                params=params_playlist,
            )
            resp.raise_for_status()
            pdata = resp.json()
        if not pdata.get("items"):
            raise RuntimeError("YouTube playlist not found.")

        p_item = pdata["items"][0]
        snippet = p_item.get("snippet") or {}
        playlist = Playlist(
            id=p_item["id"],
            name=snippet.get("title", ""),
            description=snippet.get("description") or None,
            platform="youtube",
            platform_id=p_item.get("id"),
            external_url=f"https://www.youtube.com/playlist?list={p_item['id']}",
        )

        # Playlist items (tracks)
        # Note: 'contentDetails' in playlistItems gives videoId, but NOT duration.
        # To get duration, we'd need a secondary call for video details.
        # For Yt->Spotify transfer, duration is helpful but optional if we match by title.
        params_items = {
            "part": "snippet,contentDetails",
            "playlistId": playlist_id,
            "maxResults": 50,
        }
        tracks: List[Track] = []
        next_page_token: Optional[str] = None

        async with httpx.AsyncClient(timeout=10) as client:
            while True:
                if next_page_token:
                    params_items["pageToken"] = next_page_token
                resp = await client.get(
                    f"{YOUTUBE_API_BASE}/playlistItems",
                    headers=headers,
                    params=params_items,
                )
                resp.raise_for_status()
                data = resp.json()

                for item in data.get("items", []):
                    s = item.get("snippet") or {}
                    title = s.get("title", "")
                    
                    # Try extraction on the source track too
                    artist, extracted_title = extract_artist_title(title)
                    
                    tracks.append(
                        Track(
                            id=item["id"],
                            title=title, # Full title as fallback
                            artists=[artist] if artist else [],
                            album=None,
                            duration_ms=None, # Expensive to fetch for all, leaving simplified
                            platform="youtube",
                            platform_id=item.get("contentDetails", {}).get("videoId"),
                        )
                    )

                next_page_token = data.get("nextPageToken")
                if not next_page_token:
                    break

        return playlist, tracks



