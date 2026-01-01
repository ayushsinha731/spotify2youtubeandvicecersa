import secrets
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.deps import SessionDep, save_session, SESSION_COOKIE_NAME
from config import settings


router = APIRouter(prefix="/auth/google", tags=["google-auth"])

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"

YOUTUBE_SCOPES = "https://www.googleapis.com/auth/youtube"

@router.get("/login")
async def google_login(session: SessionDep, request: Request, sid: str | None = None):
    """
    Redirect the user to Google's OAuth consent screen for YouTube access.

    Optional `sid` query param works the same way as in the Spotify flow.
    """

    state = secrets.token_urlsafe(16)
    session.google_state = state
    if sid:
        # Align this session document with the Streamlit session id so tokens
        # are available when API requests use X-Session-ID.
        session.session_id = sid

    await save_session(request)

    params = {
        "client_id": settings.GOOGLE_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": settings.GOOGLE_REDIRECT_URI,
        "scope": YOUTUBE_SCOPES,
        "state": state,
        "access_type": "offline",
        "include_granted_scopes": "true",
        "prompt": "consent",
    }

    query = "&".join(f"{k}={httpx.QueryParams({k: v})[k]}" for k, v in params.items())
    redirect_url = f"{GOOGLE_AUTH_URL}?{query}"
    response = RedirectResponse(url=redirect_url)
    # Ensure the browser's cookie session id matches the updated session_id.
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=session.session_id,
        httponly=True,
    )
    return response


@router.get("/callback")
async def google_callback(
    request: Request,
    session: SessionDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    if error:
        raise HTTPException(status_code=400, detail=f"Google authorization error: {error}")

    if not code or not state:
        raise HTTPException(status_code=400, detail="Missing code or state from Google callback.")

    if not session.google_state or state != session.google_state:
        raise HTTPException(status_code=400, detail="Invalid Google state parameter.")

    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": settings.GOOGLE_REDIRECT_URI,
        "client_id": settings.GOOGLE_CLIENT_ID,
        "client_secret": settings.GOOGLE_CLIENT_SECRET,
    }

    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.post(GOOGLE_TOKEN_URL, data=data)
        try:
            resp.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise HTTPException(status_code=400, detail=f"Failed to exchange Google code: {exc}") from exc
        token_data = resp.json()

    session.google_access_token = token_data.get("access_token")
    session.google_refresh_token = token_data.get("refresh_token")
    expires_in = token_data.get("expires_in", 3600)
    session.google_expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in - 30)
    session.google_state = None

    await save_session(request)

    return JSONResponse({"status": "ok", "provider": "google"})


