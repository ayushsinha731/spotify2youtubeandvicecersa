from datetime import datetime, timedelta
from typing import List, Optional

import httpx

from app.models import Playlist, SessionData, Track, NormalizedTrack
from config import settings
from db.mongo import get_db


SPOTIFY_API_BASE = "https://api.spotify.com/v1"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"


class SpotifyClient:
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
        """Refresh the Spotify access token if it is expired."""

        if not self.session.spotify_access_token:
            return

        expires_at = self.session.spotify_expires_at
        if expires_at:
            # Normalise to naive UTC to avoid naive/aware comparison issues.
            if expires_at.tzinfo is not None:
                expires_at = expires_at.replace(tzinfo=None)
                self.session.spotify_expires_at = expires_at
            if expires_at > datetime.utcnow() + timedelta(seconds=30):
                return

        if not self.session.spotify_refresh_token:
            # Cannot refresh; require re-auth.
            self.session.spotify_access_token = None
            await self._save_session()
            return

        data = {
            "grant_type": "refresh_token",
            "refresh_token": self.session.spotify_refresh_token,
            "client_id": settings.SPOTIFY_CLIENT_ID,
            "client_secret": settings.SPOTIFY_CLIENT_SECRET,
        }

        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(SPOTIFY_TOKEN_URL, data=data)
            resp.raise_for_status()
            token_data = resp.json()

        self.session.spotify_access_token = token_data.get("access_token")
        expires_in = token_data.get("expires_in", 3600)
        self.session.spotify_expires_at = datetime.utcnow() + timedelta(
            seconds=expires_in - 30
        )
        # Spotify may or may not return a new refresh_token.
        refresh_token: Optional[str] = token_data.get("refresh_token")
        if refresh_token:
            self.session.spotify_refresh_token = refresh_token

        await self._save_session()

    async def _auth_headers(self) -> dict:
        await self._refresh_token_if_needed()
        if not self.session.spotify_access_token:
            raise RuntimeError("Spotify access token is missing or expired. Please re-authenticate.")
        return {"Authorization": f"Bearer {self.session.spotify_access_token}"}

    async def get_current_user(self) -> dict:
        headers = await self._auth_headers()
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(f"{SPOTIFY_API_BASE}/me", headers=headers)
            resp.raise_for_status()
            return resp.json()

    async def list_playlists(self) -> List[Playlist]:
        """List the current user's playlists."""

        headers = await self._auth_headers()
        playlists: List[Playlist] = []
        url = f"{SPOTIFY_API_BASE}/me/playlists"
        params = {"limit": 50}

        async with httpx.AsyncClient(timeout=10) as client:
            while url:
                resp = await client.get(url, headers=headers, params=params)
                if resp.status_code >= 400:
                    # DEBUG: print Spotify's raw error body
                    print(f"Spotify list_playlists error: {resp.status_code} {resp.text}")
                    resp.raise_for_status()
                data = resp.json()
                for item in data.get("items", []):
                    playlists.append(
                        Playlist(
                            id=item["id"],
                            name=item.get("name", ""),
                            description=item.get("description") or None,
                            platform="spotify",
                            platform_id=item.get("id"),
                            external_url=item.get("external_urls", {}).get("spotify"),
                        )
                    )
                url = data.get("next")
                params = None  # Spotify encodes paging params in the 'next' URL.

        return playlists

    async def get_playlist(self, playlist_id: str) -> Playlist:
        headers = await self._auth_headers()
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(f"{SPOTIFY_API_BASE}/playlists/{playlist_id}", headers=headers)
            resp.raise_for_status()
            data = resp.json()

        return Playlist(
            id=data["id"],
            name=data.get("name", ""),
            description=data.get("description") or None,
            platform="spotify",
            platform_id=data.get("id"),
            external_url=data.get("external_urls", {}).get("spotify"),
        )

    async def get_playlist_tracks(self, playlist_id: str) -> List[Track]:
        headers = await self._auth_headers()
        url = f"{SPOTIFY_API_BASE}/playlists/{playlist_id}/tracks"
        params = {"limit": 100}
        tracks: List[Track] = []

        async with httpx.AsyncClient(timeout=10) as client:
            while url:
                resp = await client.get(url, headers=headers, params=params)
                resp.raise_for_status()
                data = resp.json()
                for item in data.get("items", []):
                    track = item.get("track") or {}
                    if not track:
                        continue
                    artists = [a.get("name", "") for a in track.get("artists", [])]
                    tracks.append(
                        Track(
                            id=track["id"],
                            title=track.get("name", ""),
                            artists=artists,
                            album=(track.get("album") or {}).get("name"),
                            duration_ms=track.get("duration_ms"),
                            platform="spotify",
                            platform_id=track.get("id"),
                        )
                    )
                url = data.get("next")
                params = None

        return tracks

    async def create_playlist(self, name: str, description: str = "") -> tuple[str, str]:
        """Create a new playlist for the current user."""

        user = await self.get_current_user()
        user_id = user["id"]
        headers = await self._auth_headers()
        payload = {"name": name, "description": description, "public": False}
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{SPOTIFY_API_BASE}/me/playlists",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
        playlist_id = data["id"]
        url = data.get("external_urls", {}).get("spotify", "")
        return playlist_id, url

    async def add_track_to_playlist(self, playlist_id: str, track_id: str) -> None:
        headers = await self._auth_headers()
        params = {"uris": f"spotify:track:{track_id}"}
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{SPOTIFY_API_BASE}/playlists/{playlist_id}/tracks",
                headers=headers,
                params=params,
            )
            resp.raise_for_status()

    async def search_tracks_for_normalized(self, normalized: NormalizedTrack) -> List[Track]:
        """Search Spotify tracks for a given normalized track."""

        headers = await self._auth_headers()
        query_parts = [normalized.title]
        if normalized.primary_artist:
            query_parts.append(normalized.primary_artist)
        if normalized.album:
            query_parts.append(normalized.album)
        query = " ".join(query_parts)

        params = {"q": query, "type": "track", "limit": 5}
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.get(f"{SPOTIFY_API_BASE}/search", headers=headers, params=params)
            resp.raise_for_status()
            data = resp.json()

        tracks: List[Track] = []
        for item in (data.get("tracks") or {}).get("items", []):
            artists = [a.get("name", "") for a in item.get("artists", [])]
            tracks.append(
                Track(
                    id=item["id"],
                    title=item.get("name", ""),
                    artists=artists,
                    album=(item.get("album") or {}).get("name"),
                    duration_ms=item.get("duration_ms"),
                    platform="spotify",
                    platform_id=item.get("id"),
                )
            )

        return tracks



