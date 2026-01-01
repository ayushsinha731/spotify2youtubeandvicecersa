import secrets
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.deps import SessionDep, save_session, SESSION_COOKIE_NAME
from config import settings


router = APIRouter(prefix="/auth/spotify", tags=["spotify-auth"])

SPOTIFY_AUTH_URL = "https://accounts.spotify.com/authorize"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"

SPOTIFY_SCOPES = "playlist-read-private playlist-read-collaborative playlist-modify-public playlist-modify-private"
#

@router.get("/login")
async def spotify_login(session: SessionDep, request: Request, sid: str | None = None):
    """
    Redirect the user to Spotify's authorization endpoint.

    An optional `sid` query parameter allows the Streamlit frontend to
    pre-select a session_id so API calls and browser flows share the same
    MongoDB session document.
    """

    state = secrets.token_urlsafe(16)
    session.spotify_state = state
    if sid:
        # Align this session document with the Streamlit session id so tokens
        # are available when API requests use X-Session-ID.
        session.session_id = sid

    await save_session(request)

    params = {
        "client_id": settings.SPOTIFY_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": settings.SPOTIFY_REDIRECT_URI,
        "scope": SPOTIFY_SCOPES,
        "state": state,
        "show_dialog": "true",
    }

    query = "&".join(f"{k}={httpx.QueryParams({k: v})[k]}" for k, v in params.items())
    redirect_url = f"{SPOTIFY_AUTH_URL}?{query}"
    response = RedirectResponse(url=redirect_url)
    # Ensure the browser's cookie session id matches the updated session_id.
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session.session_id,
        httponly=True,
    )
    return response


@router.get("/callback")
async def spotify_callback(
    request: Request,
    session: SessionDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    if error:
        raise HTTPException(status_code=400, detail=f"Spotify authorization error: {error}")

    if not code or not state:
        raise HTTPException(status_code=400, detail="Missing code or state from Spotify callback.")

    if not session.spotify_state or state != session.spotify_state:
        raise HTTPException(status_code=400, detail="Invalid Spotify state parameter.")

    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": settings.SPOTIFY_REDIRECT_URI,
        "client_id": settings.SPOTIFY_CLIENT_ID,
        "client_secret": settings.SPOTIFY_CLIENT_SECRET,
    }

    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(SPOTIFY_TOKEN_URL, data=data)
        try:
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise HTTPException(status_code=400, detail=f"Failed to exchange Spotify code: {exc}") from exc
        token_data = resp.json()

    session.spotify_access_token = token_data.get("access_token")
    session.spotify_refresh_token = token_data.get("refresh_token")
    expires_in = token_data.get("expires_in", 3600)
    session.spotify_expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in - 30)
    session.spotify_state = None

    await save_session(request)

    return JSONResponse({"status": "ok", "provider": "spotify"})


