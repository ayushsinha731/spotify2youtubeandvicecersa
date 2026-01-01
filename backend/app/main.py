from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware

from config import settings
from db.mongo import close_mongo, init_mongo
from app.auth import google as google_auth
from app.auth import spotify as spotify_auth
from app.clients.spotify_client import SpotifyClient
from app.clients.youtube_client import YouTubeClient
from app.deps import SessionDep
from app.models import TransferRequest
from app.services.transfer import transfer_spotify_to_youtube, transfer_youtube_to_spotify


app = FastAPI(title="Spotify–YouTube Converter Backend")


# Basic CORS to allow the local Streamlit app to call the backend.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:8501", "http://127.0.0.1:8501"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.on_event("startup")
async def _startup() -> None:
    init_mongo(settings.MONGODB_URI, settings.MONGODB_DB_NAME)


@app.on_event("shutdown")
async def _shutdown() -> None:
    await close_mongo()


@app.get("/")
async def healthcheck():
    return {"status": "ok", "service": "spotify-youtube-backend"}


app.include_router(spotify_auth.router)
app.include_router(google_auth.router)


@app.get("/api/status/spotify")
async def spotify_status(session: SessionDep):
    connected = bool(session.spotify_access_token)
    return {"connected": connected}


@app.get("/api/status/google")
async def google_status(session: SessionDep):
    connected = bool(session.google_access_token)
    return {"connected": connected}


@app.get("/api/playlists/spotify")
async def spotify_playlists(session: SessionDep):
    if not session.spotify_access_token:
        return {"connected": False, "playlists": []}

    client = SpotifyClient(session)
    playlists = await client.list_playlists()
    return {"connected": True, "playlists": playlists}


@app.get("/api/playlists/youtube")
async def youtube_playlists(session: SessionDep):
    if not session.google_access_token:
        return {"connected": False, "playlists": []}

    client = YouTubeClient(session)
    playlists = await client.list_playlists()
    return {"connected": True, "playlists": playlists}


@app.post("/api/transfer/spotify-to-youtube")
async def api_transfer_spotify_to_youtube(session: SessionDep, req: TransferRequest):
    if not session.spotify_access_token or not session.google_access_token:
        raise HTTPException(status_code=400, detail="Both Spotify and Google must be connected.")
    if req.source_platform != "spotify" or req.target_platform != "youtube":
        raise HTTPException(status_code=400, detail="Invalid platform combination for this endpoint.")

    sp_client = SpotifyClient(session)
    yt_client = YouTubeClient(session)
    result = await transfer_spotify_to_youtube(sp_client, yt_client, req)
    return result


@app.post("/api/transfer/youtube-to-spotify")
async def api_transfer_youtube_to_spotify(session: SessionDep, req: TransferRequest):
    if not session.spotify_access_token or not session.google_access_token:
        raise HTTPException(status_code=400, detail="Both Spotify and Google must be connected.")
    if req.source_platform != "youtube" or req.target_platform != "spotify":
        raise HTTPException(status_code=400, detail="Invalid platform combination for this endpoint.")

    sp_client = SpotifyClient(session)
    yt_client = YouTubeClient(session)
    result = await transfer_youtube_to_spotify(yt_client, sp_client, req)
    return result



