from datetime import datetime
from typing import List, Literal, Optional

from pydantic import BaseModel, Field


Platform = Literal["spotify", "youtube"]


class Track(BaseModel):
    id: str
    title: str
    artists: List[str] = Field(default_factory=list)
    album: Optional[str] = None
    duration_ms: Optional[int] = None
    platform: Platform
    platform_id: Optional[str] = None


class Playlist(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    platform: Platform
    platform_id: Optional[str] = None
    external_url: Optional[str] = None


class NormalizedTrack(BaseModel):
    """Platform-agnostic track representation used for matching."""

    title: str
    primary_artist: Optional[str] = None
    album: Optional[str] = None
    duration_ms: Optional[int] = None


class SessionData(BaseModel):
    """Session data persisted in MongoDB keyed by session_id."""

    session_id: str

    # Spotify tokens
    spotify_access_token: Optional[str] = None
    spotify_refresh_token: Optional[str] = None
    spotify_expires_at: Optional[datetime] = None
    spotify_state: Optional[str] = None

    # Google / YouTube tokens
    google_access_token: Optional[str] = None
    google_refresh_token: Optional[str] = None
    google_expires_at: Optional[datetime] = None
    google_state: Optional[str] = None


class TransferRequest(BaseModel):
    """Request payload for playlist transfer operations."""

    source_platform: Platform
    target_platform: Platform
    source_playlist_id: str
    target_playlist_name: Optional[str] = None
    # Allowed duration difference in milliseconds for fuzzy matching.
    duration_tolerance_ms: int = 5000


class TransferResult(BaseModel):
    """Summary of a transfer operation."""

    source_platform: Platform
    target_platform: Platform
    source_playlist_id: str
    target_playlist_id: Optional[str] = None
    target_playlist_url: Optional[str] = None
    matched_count: int
    unmatched_count: int
    unmatched_tracks: List[NormalizedTrack] = Field(default_factory=list)



