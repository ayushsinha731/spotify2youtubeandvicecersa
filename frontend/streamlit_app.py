import os
import uuid

import requests
import streamlit as st


BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000")

def get_session_id() -> str:
    if "session_id" not in st.session_state:
        st.session_state["session_id"] = str(uuid.uuid4())
    return st.session_state["session_id"]


def backend_get(path: str):
    sid = get_session_id()
    headers = {"X-Session-ID": sid}
    resp = requests.get(f"{BACKEND_URL}{path}", headers=headers, timeout=10)
    resp.raise_for_status()
    return resp.json()


def backend_post(path: str, json: dict):
    sid = get_session_id()
    headers = {"X-Session-ID": sid}
    resp = requests.post(f"{BACKEND_URL}{path}", headers=headers, json=json, timeout=60)
    resp.raise_for_status()
    return resp.json()


st.set_page_config(page_title="Spotify–YouTube Connector", layout="centered")

st.title("Spotify–YouTube Playlist Connector")
st.write(
    "Connect your Spotify and Google/YouTube accounts, then view your playlists. "
    "Playlist transfer will be available in a future version."
)

session_id = get_session_id()
st.info(f"Session ID (for debugging): `{session_id}`")

st.header("1. Connect accounts")

col1, col2 = st.columns(2)

with col1:
    st.subheader("Spotify")
    spotify_login_url = f"{BACKEND_URL}/auth/spotify/login?sid={session_id}"
    st.markdown(f"[Open Spotify login]({spotify_login_url})", unsafe_allow_html=True)

with col2:
    st.subheader("Google / YouTube")
    google_login_url = f"{BACKEND_URL}/auth/google/login?sid={session_id}"
    st.markdown(f"[Open Google login]({google_login_url})", unsafe_allow_html=True)

if st.button("Refresh connection status"):
    try:
        spotify_status = backend_get("/api/status/spotify")
        google_status = backend_get("/api/status/google")
        st.session_state["spotify_connected"] = spotify_status.get("connected", False)
        st.session_state["google_connected"] = google_status.get("connected", False)
    except Exception as exc:  # noqa: BLE001
        st.error(f"Failed to refresh status: {exc}")

spotify_connected = st.session_state.get("spotify_connected", False)
google_connected = st.session_state.get("google_connected", False)

st.write(f"**Spotify connected:** {'Connected' if spotify_connected else 'Please Try Again'}")
st.write(f"**Google/YouTube connected:** {'Connected' if google_connected else 'Please Try Again'}")

st.header("2. View playlists & transfer")

if not spotify_connected and not google_connected:
    st.warning("Connect at least one account above, then click 'Refresh connection status'.")
else:
    # Preload playlists once for selection and optional inspection.
    spotify_playlists = []
    youtube_playlists = []

    if spotify_connected:
        try:
            data = backend_get("/api/playlists/spotify")
            spotify_playlists = data.get("playlists", [])
        except Exception as exc:  # noqa: BLE001
            st.error(f"Failed to load Spotify playlists: {exc}")

    if google_connected:
        try:
            data = backend_get("/api/playlists/youtube")
            youtube_playlists = data.get("playlists", [])
        except Exception as exc:  # noqa: BLE001
            st.error(f"Failed to load YouTube playlists: {exc}")

    tabs = []
    if spotify_connected:
        tabs.append("Spotify")
    if google_connected:
        tabs.append("YouTube")

    selected_tabs = st.tabs(tabs) if tabs else []
    idx = 0

    if spotify_connected:
        with selected_tabs[idx]:
            st.subheader("Spotify playlists")
            if not spotify_playlists:
                st.info("No Spotify playlists found or access denied.")
            else:
                names = [p.get("name") for p in spotify_playlists]
                selected = st.selectbox("Select a playlist to inspect", names)
                if selected:
                    st.json(spotify_playlists[names.index(selected)])
        idx += 1

    if google_connected:
        with selected_tabs[idx]:
            st.subheader("YouTube playlists")
            if not youtube_playlists:
                st.info("No YouTube playlists found or access denied.")
            else:
                names = [p.get("name") for p in youtube_playlists]
                selected = st.selectbox("Select a playlist to inspect", names, key="yt_inspect")
                if selected:
                    st.json(youtube_playlists[names.index(selected)])

    st.subheader("Transfer playlists")
    if not (spotify_connected and google_connected):
        st.info("Connect both Spotify and Google to use transfer.")
    else:
        direction = st.radio(
            "Direction",
            options=["Spotify → YouTube", "YouTube → Spotify"],
            horizontal=True,
        )

        if direction == "Spotify → YouTube":
            if not spotify_playlists:
                st.warning("No Spotify playlists available.")
            else:
                names = [p.get("name") for p in spotify_playlists]
                choice = st.selectbox("Source Spotify playlist", names, key="sp_src")
                target_name = st.text_input("Target YouTube playlist name (optional)", "")
                if st.button("Start transfer to YouTube"):
                    src = spotify_playlists[names.index(choice)]
                    payload = {
                        "source_platform": "spotify",
                        "target_platform": "youtube",
                        "source_playlist_id": src.get("id"),
                    }
                    if target_name:
                        payload["target_playlist_name"] = target_name
                    with st.spinner("Transferring playlist to YouTube..."):
                        try:
                            result = backend_post("/api/transfer/spotify-to-youtube", payload)
                            st.success(
                                f"Done. Matched {result['matched_count']} tracks, "
                                f"{result['unmatched_count']} unmatched."
                            )
                            if result.get("target_playlist_url"):
                                st.markdown(
                                    f"[Open new YouTube playlist]({result['target_playlist_url']})",
                                    unsafe_allow_html=True,
                                )
                            if result.get("unmatched_tracks"):
                                with st.expander("View unmatched tracks"):
                                    st.json(result["unmatched_tracks"])
                        except Exception as exc:  # noqa: BLE001
                            st.error(f"Transfer failed: {exc}")
        else:
            if not youtube_playlists:
                st.warning("No YouTube playlists available.")
            else:
                names = [p.get("name") for p in youtube_playlists]
                choice = st.selectbox("Source YouTube playlist", names, key="yt_src")
                target_name = st.text_input("Target Spotify playlist name (optional)", key="sp_target_name")
                if st.button("Start transfer to Spotify"):
                    src = youtube_playlists[names.index(choice)]
                    payload = {
                        "source_platform": "youtube",
                        "target_platform": "spotify",
                        "source_playlist_id": src.get("id"),
                    }
                    if target_name:
                        payload["target_playlist_name"] = target_name
                    with st.spinner("Transferring playlist to Spotify..."):
                        try:
                            result = backend_post("/api/transfer/youtube-to-spotify", payload)
                            st.success(
                                f"Done. Matched {result['matched_count']} tracks, "
                                f"{result['unmatched_count']} unmatched."
                            )
                            if result.get("target_playlist_url"):
                                st.markdown(
                                    f"[Open new Spotify playlist]({result['target_playlist_url']})",
                                    unsafe_allow_html=True,
                                )
                            if result.get("unmatched_tracks"):
                                with st.expander("View unmatched tracks"):
                                    st.json(result["unmatched_tracks"])
                        except Exception as exc:  # noqa: BLE001
                            st.error(f"Transfer failed: {exc}")


