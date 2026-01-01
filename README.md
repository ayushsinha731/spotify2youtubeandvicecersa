# Spotify–YouTube Playlist Converter (Auth + Listing)

This project is a backend + Streamlit frontend for connecting your Spotify and Google/YouTube accounts, then listing your playlists from each service. Playlist transfer logic will be added in a later phase.

## Components

- **FastAPI backend** for OAuth callbacks, token storage (MongoDB), and playlist/status APIs.
- **MongoDB** for persisting per-session OAuth tokens.
- **Streamlit frontend** for initiating OAuth flows and viewing playlist lists.
- **Docker** for easy containerized deployment.

## Environment Setup

### Required Environment Variables

Create a `.env` file in the project root based on `.env.example`:

```bash
cp .env.example .env
```

Then edit `.env` and fill in your OAuth credentials:

- **Spotify OAuth**: `SPOTIFY_CLIENT_ID`, `SPOTIFY_CLIENT_SECRET`, `SPOTIFY_REDIRECT_URI`
- **Google OAuth**: `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI`
- **MongoDB**: `MONGODB_URI`, `MONGODB_DB_NAME`
- **Security**: `SECRET_KEY`, `SESSION_COOKIE_NAME`

Redirect URIs should be:
- Spotify: `http://localhost:8000/auth/spotify/callback`
- Google: `http://localhost:8000/auth/google/callback`

## 🐳 Quickstart with Docker (Recommended)

### Prerequisites
- [Docker](https://docs.docker.com/get-docker/) and [Docker Compose](https://docs.docker.com/compose/install/)
- Spotify and Google OAuth credentials

### Steps

1. **Clone and navigate to the project:**
   ```bash
   cd spotify2yttandViceVersa
   ```

2. **Create `.env` file from template:**
   ```bash
   cp .env.example .env
   # Edit .env and add your OAuth credentials
   ```

3. **Start all services:**
   ```bash
   docker-compose up --build
   ```

4. **Access the application:**
   - **Streamlit UI**: http://localhost:8501
   - **Backend API Docs**: http://localhost:8000/docs
   - **MongoDB**: localhost:27017

5. **Stop services:**
   ```bash
   docker-compose down
   ```

### Docker Management

**View logs:**
```bash
docker-compose logs -f          # All services
docker-compose logs -f backend  # Backend only
docker-compose logs -f frontend # Frontend only
```

**Restart a specific service:**
```bash
docker-compose restart backend
```

**Clean up (including volumes):**
```bash
docker-compose down -v
```

## 💻 Local Development (Without Docker)

### Prerequisites
- Python 3.11+
- MongoDB running locally
- Virtual environment tool (venv, virtualenv, etc.)

### Steps

1. **Set up backend:**
   ```bash
   cd backend
   python -m venv venv
   source venv/bin/activate  # On Windows: venv\Scripts\activate
   pip install -r requirements.txt
   ```

2. **Set up frontend:**
   ```bash
   cd frontend
   python -m venv venv
   source venv/bin/activate
   pip install -r requirements.txt
   ```

3. **Create `.env` file** (see Environment Setup above)

4. **Run backend:**
   ```bash
   cd backend
   uvicorn app.main:app --reload
   ```

5. **Run frontend:**
   ```bash
   cd frontend
   streamlit run streamlit_app.py
   ```

6. **Access the application:**
   - Streamlit UI: http://localhost:8501
   - Backend API: http://localhost:8000/docs

## Usage

1. **Connect your accounts:**
   - Click the Spotify/Google login links in the Streamlit UI
   - Complete OAuth authorization in your browser
   - Click "Refresh connection status" to verify

2. **View playlists:**
   - Browse your Spotify and YouTube playlists
   - Select playlists to inspect details

3. **Transfer playlists:**
   - Choose transfer direction (Spotify → YouTube or vice versa)
   - Select source playlist
   - Optionally specify target playlist name
   - Click transfer button and wait for completion

## Troubleshooting

### Docker Issues

**Services won't start:**
```bash
# Check logs for errors
docker-compose logs

# Rebuild from scratch
docker-compose down -v
docker-compose build --no-cache
docker-compose up
```

**MongoDB connection errors:**
- Ensure `MONGODB_URI=mongodb://mongodb:27017` in `.env` for Docker
- For local dev, use `mongodb://localhost:27017`

**OAuth redirect errors:**
- Verify redirect URIs in `.env` match your OAuth app settings
- Should be `http://localhost:8000/auth/{spotify,google}/callback`

### General Issues

**"Connection refused" errors:**
- Ensure backend is running and healthy: `curl http://localhost:8000/`
- Check firewall isn't blocking ports 8000, 8501, 27017

**Playlists not loading:**
- Verify you clicked "Refresh connection status" after OAuth
- Check backend logs for API errors: `docker-compose logs backend`

## API Documentation

- Visit `http://localhost:8000/docs` to inspect the backend API and try the status/playlist endpoints.
- Use the Streamlit UI for a full flow:
  - Generate a session (automatically) and open the Spotify / Google login links.
  - After completing OAuth in your browser, click **Refresh connection status**.
  - Use the **View playlists** section to fetch and browse Spotify/YouTube playlists.



