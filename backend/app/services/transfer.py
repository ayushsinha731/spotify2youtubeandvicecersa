from __future__ import annotations

from typing import List, Tuple, Optional

from rapidfuzz import fuzz

from app.clients.spotify_client import SpotifyClient
from app.clients.youtube_client import YouTubeClient
from app.models import NormalizedTrack, TransferRequest, TransferResult
from app.utils.normalization import normalize_text


def _calculate_match_score(
    spotify_track: NormalizedTrack,
    candidate: NormalizedTrack,
    tolerance_ms: int,
) -> float:
    """
    Calculate a weighted match score between 0.0 and 100.0.
    
    Handles missing or None fields gracefully.
    """
    
    # 1. Duration Check (Binary or Penalty)
    duration_score = 1.0
    if spotify_track.duration_ms and candidate.duration_ms:
        diff = abs(spotify_track.duration_ms - candidate.duration_ms)
        if diff > tolerance_ms:
            # Heavy penalty for duration mismatch
            duration_score = 0.5
        else:
            duration_score = 1.0

    # 2. Text Normalization
    sp_title = normalize_text(spotify_track.title)
    sp_artist = normalize_text(spotify_track.primary_artist)
    
    cand_title = normalize_text(candidate.title)
    # Safely get extracted_title if it exists
    cand_extracted_title = normalize_text(getattr(candidate, 'extracted_title', None))
    cand_artist = normalize_text(candidate.primary_artist)

    # Use extracted title if available and reasonable length, otherwise use full video title
    target_title_for_matching = cand_extracted_title if cand_extracted_title and len(cand_extracted_title) > 2 else cand_title
    
    # Guard against empty strings
    if not sp_title or not target_title_for_matching:
        return 0.0

    # 3. Fuzzy Matching
    
    # Title Score (Weight: 60%)
    title_ratio = fuzz.ratio(sp_title, target_title_for_matching)
    partial_ratio = fuzz.partial_ratio(sp_title, target_title_for_matching)
    # Weighted average of full ratio and partial (favor full matches)
    title_score = (title_ratio * 0.7) + (partial_ratio * 0.3)
    
    # Artist Score (Weight: 40%)
    artist_score = 0.0
    if sp_artist:
        # Check against candidate artist (channel or extracted)
        # Also check if artist name appears in the full video title
        
        # 1. Direct artist match (extracted or channel)
        direct_artist_match = 0.0
        if cand_artist:
            direct_artist_match = fuzz.ratio(sp_artist, cand_artist)
        
        # 2. Appearance in title match
        title_appearance_match = fuzz.partial_ratio(sp_artist, cand_title) if cand_title else 0.0
        
        artist_score = max(direct_artist_match, title_appearance_match)
    else:
        # If no artist on Spotify track (unlikely), treat as neutral
        artist_score = 50.0

    # Composite Score
    final_score = (title_score * 0.6) + (artist_score * 0.4)
    
    # Apply duration penalty/multiplier
    final_score *= duration_score
    
    return final_score


def _best_youtube_match(
    normalized: NormalizedTrack,
    candidates: List[NormalizedTrack],
    tolerance_ms: int,
) -> Tuple[int | None, NormalizedTrack | None]:
    """
    Find best match using weighted fuzzy scoring.
    """
    best_index: int | None = None
    best_candidate: NormalizedTrack | None = None
    best_score = 0.0
    
    # Minimum score threshold to consider a match valid
    THRESHOLD = 70.0

    for idx, cand in enumerate(candidates):
        score = _calculate_match_score(normalized, cand, tolerance_ms)
        
        if score > best_score and score >= THRESHOLD:
            best_score = score
            best_index = idx
            best_candidate = cand

    print(f"Match logic: '{normalized.title}' by '{normalized.primary_artist}' -> Best Score: {best_score:.1f} (Threshold: {THRESHOLD})")
    return best_index, best_candidate


async def transfer_spotify_to_youtube(
    spotify_client: SpotifyClient,
    youtube_client: YouTubeClient,
    req: TransferRequest,
) -> TransferResult:
    # Fetch source playlist metadata and tracks from Spotify.
    sp_playlist = await spotify_client.get_playlist(req.source_playlist_id)
    sp_tracks = await spotify_client.get_playlist_tracks(req.source_playlist_id)

    normalized_tracks: List[NormalizedTrack] = []
    for t in sp_tracks:
        normalized_tracks.append(
            NormalizedTrack(
                title=t.title,
                primary_artist=t.artists[0] if t.artists else None,
                album=t.album,
                duration_ms=t.duration_ms,
            )
        )

    # Create target playlist on YouTube.
    target_name = req.target_playlist_name or sp_playlist.name
    yt_playlist_id, yt_url = await youtube_client.create_playlist(
        title=target_name,
        description=sp_playlist.description or "",
    )

    matched_count = 0
    unmatched: List[NormalizedTrack] = []

    for norm in normalized_tracks:
        videos = await youtube_client.search_videos_for_track(norm)
        
        # Convert search results to NormalizedTrack candidates
        cand_norms: List[NormalizedTrack] = []
        for v in videos:
            # We add a dynamic attribute for extracted_title to help the matcher
            # This is a bit hacky on the Pydantic model but works for runtime logic
            # OR we can update the model. Let's stick to the model definition for safety
            # reusing 'album' field or just relying on internal logic? 
            # Ideally we update NormalizedTrack model, but for now let's monkey-patch or use a dict approach in matcher?
            # Actually, let's just update the model in models.py to allow flexibility OR subclass.
            # Simplified: We'll pass the dict-like object or update model. 
            # Let's instantiate NormalizedTrack and attach extra data if needed, or update model. 
            # NOTE: For now, I'll update NormalizedTrack model to included extracted_title
            
            c = NormalizedTrack(
                title=v["title"],
                primary_artist=v.get("primary_artist"),
                album=v.get("album"),
                duration_ms=v.get("duration_ms"),
            )
            # Attach extra data for scoring
            c.extracted_title = v.get("extracted_title")  # type: ignore
            cand_norms.append(c)

        idx, _ = _best_youtube_match(norm, cand_norms, req.duration_tolerance_ms)
        if idx is None:
            unmatched.append(norm)
            continue

        await youtube_client.add_video_to_playlist(yt_playlist_id, videos[idx]["video_id"])
        matched_count += 1

    return TransferResult(
        source_platform="spotify",
        target_platform="youtube",
        source_playlist_id=req.source_playlist_id,
        target_playlist_id=yt_playlist_id,
        target_playlist_url=yt_url,
        matched_count=matched_count,
        unmatched_count=len(unmatched),
        unmatched_tracks=unmatched,
    )


async def transfer_youtube_to_spotify(
    youtube_client: YouTubeClient,
    spotify_client: SpotifyClient,
    req: TransferRequest,
) -> TransferResult:
    yt_playlist, yt_tracks = await youtube_client.get_playlist_with_tracks(req.source_playlist_id)

    normalized_tracks: List[NormalizedTrack] = []
    for t in yt_tracks:
        normalized_tracks.append(
            NormalizedTrack(
                title=t.title,
                primary_artist=t.artists[0] if t.artists else None,
                album=t.album,
                duration_ms=t.duration_ms,
            )
        )

    target_name = req.target_playlist_name or yt_playlist.name
    sp_playlist_id, sp_url = await spotify_client.create_playlist(
        name=target_name,
        description=yt_playlist.description or "",
    )

    matched_count = 0
    unmatched: List[NormalizedTrack] = []

    for norm in normalized_tracks:
        tracks = await spotify_client.search_tracks_for_normalized(norm)
        cand_norms = [
            NormalizedTrack(
                title=t.title,
                primary_artist=t.artists[0] if t.artists else None,
                album=t.album,
                duration_ms=t.duration_ms,
            )
            for t in tracks
        ]
        
        # We use the same matcher, but Spotify titles are usually clean so extraction isn't as critical
        idx, _ = _best_youtube_match(norm, cand_norms, req.duration_tolerance_ms)
        if idx is None:
            unmatched.append(norm)
            continue

        await spotify_client.add_track_to_playlist(sp_playlist_id, tracks[idx].platform_id or tracks[idx].id)
        matched_count += 1

    return TransferResult(
        source_platform="youtube",
        target_platform="spotify",
        source_playlist_id=req.source_playlist_id,
        target_playlist_id=sp_playlist_id,
        target_playlist_url=sp_url,
        matched_count=matched_count,
        unmatched_count=len(unmatched),
        unmatched_tracks=unmatched,
    )


