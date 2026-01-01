import re
import unicodedata
from typing import Optional, Tuple

def normalize_text(text: Optional[str]) -> str:
    """
    Normalize text for better matching.
    - Remove accents
    - Lowercase
    - Remove special characters
    - Remove common 'fluff' (official video, lyrics, etc.)
    
    Returns empty string if input is None or empty.
    """
    if not text or not isinstance(text, str):
        return ""
    
    try:
        # Unicode normalization (NFKD) and ASCII conversion
        text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode('utf-8')
        text = text.lower()

        # Remove fluff terms (regex for better coverage)
        fluff_patterns = [
            r"\(official\s+video\)",
            r"\(official\s+audio\)",
            r"\(lyrics\)",
            r"\(lyric\s+video\)",
            r"\[official\s+video\]",
            r"\[official\s+audio\]",
            r"\(visualizer\)",
            r"official\s+video",
            r"official\s+audio",
            r"feat\.",
            r"ft\.",
            r"featuring",
        ]
        for pattern in fluff_patterns:
            text = re.sub(pattern, "", text, flags=re.IGNORECASE)

        # Remove special characters / extra spaces
        text = re.sub(r"[^a-z0-9\s]", "", text)
        text = re.sub(r"\s+", " ", text).strip()
        
        return text
    except Exception:
        # Fallback: return empty string on any error
        return ""

def extract_artist_title(youtube_title: str) -> Tuple[Optional[str], Optional[str]]:
    """
    Attempt to extract artist and title from a YouTube video title.
    Assumes "Artist - Title" or "Artist – Title" format.
    
    Returns (None, None) if extraction fails or input is invalid.
    """
    if not youtube_title or not isinstance(youtube_title, str):
        return None, None
    
    try:
        separators = [r"\s-\s", r"\s–\s", r"\s—\s", r"\s:\s", r"\s\|\s"]
        
        for sep in separators:
            parts = re.split(sep, youtube_title, maxsplit=1)
            if len(parts) == 2:
                artist = parts[0].strip()
                title = parts[1].strip()
                # Validate that both parts are non-empty
                if artist and title:
                    return artist, title
                
        return None, None
    except Exception:
        return None, None
