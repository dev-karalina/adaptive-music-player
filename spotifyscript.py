import spotipy
from spotipy.oauth2 import SpotifyOAuth
from spotipy.exceptions import SpotifyException
from pathlib import Path
import time
import re

CLIENT_ID = "6a11b256091b4d5db98cc76d2d5cd973"
CLIENT_SECRET = "243ca53cc88c456d9d907d0fe2793840"
REDIRECT_URI = "http://127.0.0.1:8000/callback"

BASE_DIR = Path(__file__).parent
SONGS_DIR = BASE_DIR / "songs"

auth_manager = SpotifyOAuth(
    client_id=CLIENT_ID,
    client_secret=CLIENT_SECRET,
    redirect_uri=REDIRECT_URI,
    scope="user-read-private user-read-email",
    cache_path=".spotify_cache"
)
sp = spotipy.Spotify(auth_manager=auth_manager)

def parse_name(stem: str):
    if ' - ' in stem:
        artist, track = stem.split(' - ', 1)
        return artist.strip(), track.strip()
    return None, stem.strip()

def _norm(s: str) -> str:
    if not s:
        return ""
    s = s.lower()
    s = re.sub(r"(\(|\[).*?(\)|\])", "", s)
    s = re.sub(r"\bfeat\.?|\bfeaturing\b|\bremaster(?:ed)?\b|\blive\b", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s+", " ", s)
    return s.strip()

def get_genres_for_artist(artist_name: str):
    if not artist_name:
        return []
    res = sp.search(q=f"artist:{artist_name}", type='artist', limit=1)
    items = res.get('artists', {}).get('items', [])
    if not items:
        return []
    artist_id = items[0]['id']
    info = sp.artist(artist_id)
    return info.get('genres', [])

def try_track_search(track: str, artist: str|None, market: str|None = "PL"):
    if artist:
        query = f"track:{track} artist:{artist}"
    else:
        query = f"track:{track}"
    res = sp.search(q=query, type='track', limit=5, market=market)
    items = res.get('tracks', {}).get('items', [])
    if not items:
        return None
    
    t_norm = _norm(track)
    a_norm = _norm(artist) if artist else None
    best = None
    best_score = -1
    for it in items:
        title = it.get('name', '')
        art = it.get('artists', [{}])[0].get('name', '')
        score = 0
        if _norm(title) == t_norm:
            score += 2
        if a_norm and _norm(art) == a_norm:
            score += 2
        score += it.get('popularity', 0) / 100.0
        if score > best_score:
            best_score = score
            best = it
    if best and best.get('artists'):
        return best['artists'][0]['name']
    return None

def get_track_id(track: str, artist: str|None = None, market: str|None = "PL"):
    queries = []
    if artist:
        queries.append(f"track:{track} artist:{artist}")
        queries.append(f"artist:{artist} track:{track}")
        t_norm = _norm(track)
        a_norm = _norm(artist)
        if t_norm and a_norm:
            queries.append(f"track:{t_norm} artist:{a_norm}")
    else:
        queries.append(f"track:{track}")
        t_norm = _norm(track)
        if t_norm:
            queries.append(f"track:{t_norm}")
    
    best = None
    best_score = -1
    
    for query in queries:
        try:
            res = sp.search(q=query, type='track', limit=5, market=market)
            items = res.get('tracks', {}).get('items', [])
            
            if not items:
                continue
            
            t_norm = _norm(track)
            a_norm = _norm(artist) if artist else None
            
            for it in items:
                title = it.get('name', '')
                art = it.get('artists', [{}])[0].get('name', '')
                score = 0
                
                if _norm(title) == t_norm:
                    score += 2
                
                if artist and a_norm and _norm(art) == a_norm:
                    score += 2
                
                score += it.get('popularity', 0) / 100.0
                
                if score > best_score:
                    best_score = score
                    best = it
            
            if best_score >= 3.5:
                break
                
        except SpotifyException:
            continue
    
    return best['id'] if best else None

def check_genres(file_paths=None):
    if file_paths is None:
        if not SONGS_DIR.exists():
            print(f"Brak folderu {SONGS_DIR}")
            return {}
        files = [p for p in SONGS_DIR.iterdir() if p.is_file()]
    else:
        files = [Path(fp) for fp in file_paths]
    
    print(f"Plików do sprawdzenia: {len(files)}")
    artist_genres = {}
    for p in files:
        stem = p.stem
        artist, track = parse_name(stem)
        resolved_artist = artist
        if not resolved_artist:
            resolved_artist = try_track_search(track, None)
        else:
            test_artist = try_track_search(track, artist)
            if test_artist:
                resolved_artist = test_artist
        genres = get_genres_for_artist(resolved_artist) if resolved_artist else []
        genres_txt = ', '.join(genres) if genres else 'brak'
        artist_genres[p] = (resolved_artist, genres)
        print(f"{p.name}: artist={artist_genres[p][0] or 'UNKNOWN'} | genres={', '.join(artist_genres[p][1]) if artist_genres[p][1] else 'brak'}")
        time.sleep(0.2)
    return artist_genres

if __name__ == "__main__":
    track_id = get_track_id("cliche", "2hollis")
    print(f"Track ID: {track_id}")
    
    if track_id:
        try:
            audio_features = sp.audio_features(track_id)
            
            if isinstance(audio_features, list):
                features = audio_features[0]
            else:
                features = audio_features
            
            print(f"\n{'='*80}")
            print(f"AUDIO FEATURES:")
            print(f"{'='*80}")
            
            key_map = {
                0: 'C', 1: 'C#/Db', 2: 'D', 3: 'D#/Eb', 4: 'E', 5: 'F', 
                6: 'F#/Gb', 7: 'G', 8: 'G#/Ab', 9: 'A', 10: 'A#/Bb', 11: 'B'
            }
            
            print(f"Tempo (BPM): {features.get('tempo', 'N/A'):.2f}")
            print(f"Key: {key_map.get(features.get('key'), 'N/A')} ({features.get('key')})")
            print(f"Mode: {'major' if features.get('mode') == 1 else 'minor' if features.get('mode') == 0 else 'N/A'}")
            print(f"Time Signature: {features.get('time_signature', 'N/A')}/4")
            print(f"Duration: {features.get('duration_ms', 0) / 1000:.2f}s")
            print(f"Loudness: {features.get('loudness', 'N/A'):.2f} dB")
            
            print(f"\nWłaściwości muzyczne (0.0 - 1.0):")
            print(f"  Acousticness: {features.get('acousticness', 'N/A'):.3f}")
            print(f"  Danceability: {features.get('danceability', 'N/A'):.3f}")
            print(f"  Energy: {features.get('energy', 'N/A'):.3f}")
            print(f"  Instrumentalness: {features.get('instrumentalness', 'N/A'):.3f}")
            print(f"  Liveness: {features.get('liveness', 'N/A'):.3f}")
            print(f"  Speechiness: {features.get('speechiness', 'N/A'):.3f}")
            print(f"  Valence: {features.get('valence', 'N/A'):.3f}")
            
            print(f"\n{'='*80}")
            print(f"PEŁNY JSON:")
            print(f"{'='*80}")
            import json
            print(json.dumps(features, indent=2, ensure_ascii=False))
            
        except SpotifyException as e:
            print(f"\nBłąd audio_features (403 - brak uprawnień): {e}")
            print("\nSpotifyClientCredentials nie ma dostępu do audio_features.")
            print("Endpoint wymaga OAuth z user authentication.")
            print("\nAlternatywa: użyj librosa do lokalnej analizy BPM/key (getbpm.py)")
    else:
        print("Nie znaleziono utworu")