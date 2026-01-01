import sys
import os
# Add backend to path for utils
sys.path.append(os.path.join(os.getcwd(), 'backend'))

from rapidfuzz import fuzz
from app.utils.normalization import normalize_text, extract_artist_title

# Mock NormalizedTrack to avoid Pydantic dependency issues in test env
class NormalizedTrack:
    def __init__(self, title, primary_artist=None, album=None, duration_ms=None, extracted_title=None):
        self.title = title
        self.primary_artist = primary_artist
        self.album = album
        self.duration_ms = duration_ms
        self.extracted_title = extracted_title

# Copied from app.services.transfer to verify logic in isolation
def _calculate_match_score(
    spotify_track: NormalizedTrack,
    candidate: NormalizedTrack,
    tolerance_ms: int,
) -> float:
    """
    Calculate a weighted match score between 0.0 and 100.0.
    """
    
    # 1. Duration Check (Binary or Penalty)
    duration_score = 1.0
    if spotify_track.duration_ms is not None and candidate.duration_ms is not None:
        diff = abs(spotify_track.duration_ms - candidate.duration_ms)
        if diff > tolerance_ms:
            duration_score = 0.5
        else:
            duration_score = 1.0

    # 2. Text Normalization
    sp_title = normalize_text(spotify_track.title)
    sp_artist = normalize_text(spotify_track.primary_artist)
    
    cand_title = normalize_text(candidate.title)
    cand_extracted_title = normalize_text(candidate.extracted_title)
    cand_artist = normalize_text(candidate.primary_artist)

    # Use extracted title if available and reasonable length, otherwise use full video title
    target_title_for_matching = cand_extracted_title if cand_extracted_title and len(cand_extracted_title) > 2 else cand_title

    # 3. Fuzzy Matching
    
    # Title Score (Weight: 60%)
    title_ratio = fuzz.ratio(sp_title, target_title_for_matching)
    partial_ratio = fuzz.partial_ratio(sp_title, target_title_for_matching)
    title_score = (title_ratio * 0.7) + (partial_ratio * 0.3)
    
    # Artist Score (Weight: 40%)
    artist_score = 0.0
    if sp_artist:
        direct_artist_match = 0.0
        if cand_artist:
            direct_artist_match = fuzz.ratio(sp_artist, cand_artist)
        
        title_appearance_match = fuzz.partial_ratio(sp_artist, cand_title)
        artist_score = max(direct_artist_match, title_appearance_match)
    else:
        artist_score = 50.0

    # Composite Score
    final_score = (title_score * 0.6) + (artist_score * 0.4)
    final_score *= duration_score
    
    return final_score

def test_normalization():
    print("Testing Normalization...")
    cases = [
        ("Hello World!", "hello world"),
        ("Song (Official Video)", "song"),
    ]
    for inp, expected in cases:
        got = normalize_text(inp)
        assert got == expected, f"Expected '{expected}', got '{got}'"
    print("✅ Normalization passed")

def test_extraction():
    print("\nTesting Extraction...")
    cases = [
        ("The Weeknd - Blinding Lights", ("The Weeknd", "Blinding Lights")),
        ("Title Only", (None, None)),
    ]
    for inp, (exp_art, exp_title) in cases:
        art, title = extract_artist_title(inp)
        assert art == exp_art, f"Expected artist '{exp_art}', got '{art}'"
        assert title == exp_title, f"Expected title '{exp_title}', got '{title}'"
    print("✅ Extraction passed")

def test_scoring():
    print("\nTesting Scoring...")
    
    # helper
    def make_track(title, artist, duration=None, extracted=None):
        return NormalizedTrack(title=title, primary_artist=artist, duration_ms=duration, extracted_title=extracted)

    # Case 1: Perfect Match
    sp = make_track("Blinding Lights", "The Weeknd", 200000)
    yt = make_track("Blinding Lights (Official Audio)", "The Weeknd", 201000, "Blinding Lights")
    score = _calculate_match_score(sp, yt, 5000)
    print(f"Perfect Match Score: {score}")
    assert score > 90

    # Case 2: Typo in Title
    sp = make_track("Hips Don't Lie", "Shakira", 200000)
    yt = make_track("Hips Dont Li", "Shakira", 200000)
    score = _calculate_match_score(sp, yt, 5000)
    print(f"Typo Match Score: {score}")
    assert score > 70

    # Case 3: Duration Mismatch
    sp = make_track("Short Song", "Artist", 180000)
    yt = make_track("Short Song 10hr", "Artist", 36000000)
    score = _calculate_match_score(sp, yt, 5000)
    print(f"Duration Mismatch Score: {score}")
    assert score < 60

    print("✅ Scoring tests passed")

if __name__ == "__main__":
    try:
        test_normalization()
        test_extraction()
        test_scoring()
        print("\n🎉 ALL TESTS PASSED")
    except AssertionError as e:
        print(f"\n❌ TEST FAILED: {e}")
        exit(1)
    except Exception as e:
        print(f"\n❌ ERROR: {e}")
        exit(1)
