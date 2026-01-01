from typing import Annotated
from uuid import uuid4

from fastapi import Cookie, Depends, Request, Response

from config import settings
from db.mongo import get_db
from app.models import SessionData


SESSION_COOKIE_NAME = settings.SESSION_COOKIE_NAME


async def _load_or_create_session(session_id: str | None, db) -> SessionData:
    if session_id:
        doc = await db.sessions.find_one({"session_id": session_id})
    else:
        doc = None

    if doc:
        return SessionData(**doc)

    new_session_id = session_id or str(uuid4())
    session = SessionData(session_id=new_session_id)
    await db.sessions.insert_one(session.model_dump())
    return session


async def get_session(
    request: Request,
    response: Response,
    cookie_session_id: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
):
    """
    Dependency that loads (or creates) a SessionData instance.

    Session identity is resolved from:
    - X-Session-ID header if present (for Streamlit/backend calls), otherwise
    - Signed cookie (SESSION_COOKIE_NAME).
    """

    header_session_id = request.headers.get("x-session-id")
    session_id = header_session_id or cookie_session_id

    db = get_db()
    session = await _load_or_create_session(session_id, db)

    # If the client did not have a cookie, set one so browser flows keep the same session.
    if not cookie_session_id:
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=session.session_id,
            httponly=True,
        )

    # Attach for downstream use (e.g. saving).
    request.state.session = session
    request.state.db = db
    return session


SessionDep = Annotated[SessionData, Depends(get_session)]


async def save_session(request: Request) -> None:
    """Persist the current request's SessionData back to MongoDB."""

    db = getattr(request.state, "db", None)
    session: SessionData | None = getattr(request.state, "session", None)
    if db is None or session is None:
        return

    await db.sessions.update_one(
        {"session_id": session.session_id},
        {"$set": session.model_dump()},
        upsert=True,
    )


