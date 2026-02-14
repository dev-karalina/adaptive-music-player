import sqlite3
import os
from mutagen import File
import spotifyscript

def create_db():
    conn = sqlite3.connect('songs.db')
    c = conn.cursor()
    c.execute('''
        CREATE TABLE IF NOT EXISTS songs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            artist TEXT NOT NULL,
            length INTEGER,
            rating INTEGER,
            genre TEXT,
            filepath TEXT NOT NULL UNIQUE
        )
    ''')
    
    c.execute('''
        CREATE TABLE IF NOT EXISTS artist (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            artist TEXT NOT NULL UNIQUE
        )
    ''')
    
    c.execute('''
        CREATE TABLE IF NOT EXISTS genres (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            genre TEXT NOT NULL UNIQUE
        )
    ''')
    
    c.execute('''
        CREATE TABLE IF NOT EXISTS artist_genres (
            artist_id INTEGER,
            genre_id INTEGER,
            PRIMARY KEY (artist_id, genre_id),
            FOREIGN KEY (artist_id) REFERENCES artist(id) ON DELETE CASCADE,
            FOREIGN KEY (genre_id) REFERENCES genres(id) ON DELETE CASCADE
        )
    ''')
    conn.commit()
    conn.close()

def add_song(title, artist, rating, filepath, length=None):
    conn = sqlite3.connect('songs.db')
    c = conn.cursor()
    c.execute('''
        INSERT OR IGNORE INTO songs (title, artist, rating, length, filepath, genre)
        VALUES (?, ?, ?, ?, ?, NULL)
    ''', (title, artist, rating, length, filepath))
    conn.commit()
    conn.close()

def get_all_songs():
    conn = sqlite3.connect('songs.db')
    c = conn.cursor()
    c.execute('SELECT * FROM songs')
    songs = c.fetchall()
    conn.close()
    return songs

def get_artist_genres():
    conn = sqlite3.connect('songs.db')
    c = conn.cursor()
    c.execute('SELECT * FROM artist_genres')
    artist_genres = c.fetchall()
    conn.close()
    return artist_genres

def get_id_rating_song(filepath):
    conn = sqlite3.connect('songs.db')
    c = conn.cursor()
    c.execute('SELECT id, rating, length FROM songs WHERE filepath = ?', (filepath,))
    result = c.fetchone()
    conn.close()
    return result[0], result[1], result[2]

def get_song_by_id(song_id):
    conn = sqlite3.connect('songs.db')
    c = conn.cursor()
    c.execute('SELECT * FROM songs WHERE id = ?', (song_id,))
    result = c.fetchone()
    conn.close()
    return result

def songs_from_rating():
    conn = sqlite3.connect('songs.db')
    c = conn.cursor()
    c.execute('SELECT * FROM songs ORDER BY rating DESC')
    songs = c.fetchall()
    conn.close()
    return songs

def load_songs_to_db_from_folder(folder_path='songs'):
    if not os.path.isabs(folder_path):
        folder_path = os.path.join(os.path.dirname(__file__), folder_path)
    
    if not os.path.exists(folder_path):
        os.makedirs(folder_path)
        print(f"Utworzono folder: {folder_path}")
        return
    
    audio_extensions = ('.mp3', '.wav', '.ogg', '.flac', '.m4a', '.aac')
    
    added_count = 0
    for filename in os.listdir(folder_path):
        if filename.lower().endswith(audio_extensions):
            filepath = os.path.join(folder_path, filename)
            
            name_without_ext = os.path.splitext(filename)[0]
            
            if ' - ' in name_without_ext:
                artist, title = name_without_ext.split(' - ', 1)
            else:
                artist = "Nieznany"
                title = name_without_ext
            
            length = None
            try:
                audio = File(filepath)
                if audio is not None and audio.info is not None:
                    length = int(audio.info.length)
            except Exception as e:
                print(f"Nie można odczytać długości dla {filename}: {e}")
            
            try:
                add_song(title.strip(), artist.strip(), 0, filepath, length)
                added_count += 1
                if length:
                    print(f"Dodano: {artist} - {title} (długość: {length}s)")
                else:
                    print(f"Dodano: {artist} - {title}")
            except Exception as e:
                print(f"Błąd przy dodawaniu {filename}: {e}")
    
    print(f"\nZaładowano {added_count} nowych piosenek do bazy danych.")
    return added_count

def show_all_songs():
    songs = get_all_songs()
    for song in songs:
        print(f"ID: {song[0]}, Tytuł: {song[1]}, Artysta: {song[2]}, Długość: {song[3]}s, Ocena: {song[4]}, Gatunek: {song[5]}, Ścieżka: {song[6]}")
    genres = get_artist_genres()
    for ag in genres:
        print(f"Artist ID: {ag[0]}, Genre ID: {ag[1]}")

def add_rating(id, rating):
    conn = sqlite3.connect('songs.db')
    c = conn.cursor()
    c.execute('''
        UPDATE songs SET rating = ? WHERE id = ?
    ''', (rating, id))
    conn.commit()
    conn.close()

def update_genres_in_db():
    songs = get_all_songs()
    file_paths = [song[11] for song in songs]
    artist_genres = spotifyscript.check_genres(file_paths)
    
    conn = sqlite3.connect('songs.db')
    c = conn.cursor()
    
    artists_added = 0
    genres_added = 0
    relationships_added = 0
    
    for filepath, (artist, genres) in artist_genres.items():
        c.execute('INSERT OR IGNORE INTO artist (artist) VALUES (?)', (artist,))
        c.execute('SELECT changes() FROM artist')
        if c.fetchone()[0] > 0:
            artists_added += 1
        
        c.execute('SELECT id FROM artist WHERE artist = ?', (artist,))
        artist_id = c.fetchone()[0]
        
        for genre in genres:
            c.execute('INSERT OR IGNORE INTO genres (genre) VALUES (?)', (genre,))
            c.execute('SELECT changes() FROM genres')
            if c.fetchone()[0] > 0:
                genres_added += 1
            
            c.execute('SELECT id FROM genres WHERE genre = ?', (genre,))
            genre_id = c.fetchone()[0]
            
            c.execute('INSERT OR IGNORE INTO artist_genres (artist_id, genre_id) VALUES (?, ?)', (artist_id, genre_id))
            c.execute('SELECT changes() FROM artist_genres')
            if c.fetchone()[0] > 0:
                relationships_added += 1
    
    conn.commit()
    conn.close()
    
    print(f"Zaktualizowano gatunki w bazie danych:")
    print(f"Artystów dodano: {artists_added}")
    print(f"Gatunków dodano: {genres_added}")
    print(f"Powiązań artysta-gatunek: {relationships_added}")

def get_artist_genres_list(artist_name: str):
    conn = sqlite3.connect('songs.db')
    c = conn.cursor()
    
    c.execute('''
        SELECT g.genre
        FROM genres g
        JOIN artist_genres ag ON g.id = ag.genre_id
        JOIN artist a ON ag.artist_id = a.id
        WHERE a.artist = ?
        ORDER BY g.genre
    ''', (artist_name,))
    
    genres = [row[0] for row in c.fetchall()]
    conn.close()
    return genres

def show_artist_genres(artist_name: str):
    genres = get_artist_genres_list(artist_name)
    
    if not genres:
        print(f"❌ Brak gatunków dla artysty: {artist_name}")
        return
    
    print(f"\n🎤 Gatunki artysty: {artist_name}")
    print(f"{'='*50}")
    for i, genre in enumerate(genres, 1):
        print(f"   {i}. {genre}")
    print(f"{'='*50}")
    print(f"Razem: {len(genres)} gatunek(ów)\n")

if __name__ == "__main__":
    create_db()
    show_all_songs()
