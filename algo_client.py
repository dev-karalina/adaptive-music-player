import argparse
import json
import math
import random
import threading
import os
import sys
import db
import sqlite3
from typing import Any, Dict, List, Optional, Tuple
from pathlib import Path

import paho.mqtt.client as mqtt

import algorithm
import spotifyscript

TOPIC_SENSORS = "sensors"
TOPIC_PLAYER  = "player"
TOPIC_MUSIC   = "music"
DB_PATH = "songs.db"

class AlgoClient:
    def __init__(
        self,
        broker_host: str,
        broker_port: int,
        qos: int = 1,
        temperature_T: float = 1.5,
        sequence_limit: int = 5,
        trend_limit: int = 2,
    ):
        self.broker_host = broker_host
        self.broker_port = broker_port
        self.qos = qos
        self.T = temperature_T
        self.sequence_limit = sequence_limit
        self.trend_limit = trend_limit

        self.player_state: Dict[str, Any] = {"state": "stopped"}
        self._event = threading.Event()
        self._shutdown = threading.Event()

        self.song_counter = 0
        self.used_song_ids = set()

        self.current_trend: Optional[str] = None
        self.current_trend_counter = 0

        self.pool: List[Tuple[tuple, float]] = []

        self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        self.client.on_connect = self._on_connect
        self.client.on_message = self._on_message

        self.last_song_id: Optional[int] = None
        self.previous_song_id: Optional[int] = None
        self.pending_cmd: str = "play"
        self._pick_lock = threading.Lock()
        self.started_once = False

    def start(self):
        self._calculate_limits()
        self.client.connect(self.broker_host, self.broker_port, 60)
        self.client.loop_start()
        try:
            self._run()
        finally:
            self.client.loop_stop()
            self.client.disconnect()

    def stop(self):
        self._shutdown.set()
        self._event.set()

    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        if reason_code != 0:
            print("MQTT connect failed.", flush=True)
            return
        client.subscribe([(TOPIC_PLAYER, self.qos), (TOPIC_SENSORS, self.qos), (TOPIC_MUSIC, self.qos)])
        print("algo_client ready", flush=True)

    def _on_message(self, client, userdata, msg):
        raw = msg.payload.decode("utf-8", errors="ignore")
        print(f"{msg.topic} {raw}", flush=True)
        try:
            data = json.loads(raw)
        except Exception:
            print("json decode failed", flush=True)
            return

        if msg.topic == TOPIC_PLAYER:
            self._handle_player(data)
        elif msg.topic == TOPIC_SENSORS:
            self._handle_sensors(data)
        elif msg.topic == TOPIC_MUSIC:
            self._handle_music_topic(data)

    def _handle_player(self, data: Dict[str, Any]):
        if not isinstance(data, dict):
            return

        cmd = data.get("cmd")
    
        if cmd is None:
            cmd = data.get("status")

        if not isinstance(cmd, str):
            return

        if cmd in ("play", "resume"):
            self.player_state["state"] = "playing"
            return

        if cmd == "song_finished":
            self.player_state["state"] = "song_finished"
            self._apply_rating_change(+1, "song_finished")
            self._event.set()
            return

        if cmd in ("skipped"):
            self.player_state["state"] = "skipped"
            pos = data.get("position", None)
            if pos is None:
                self._apply_rating_change(-1, cmd)
            else:
                try:
                    pos_f = float(pos)
                except Exception:
                    pos_f = None
                if pos_f is not None and pos_f < 0.1:
                    self._apply_rating_change(-1, f"{cmd}_early")
                else:
                    print(f"{cmd}: pos={pos}", flush=True)
                    self._refresh_pool(verbose=False)
                    self._print_full_queue()
            self._event.set()
            return

        if cmd == "stop":
            self.player_state["state"] = "stopped"
            return

        if cmd == "pause":
            self.player_state["state"] = "paused"
            return

    def _handle_sensors(self, data: Dict[str, Any]):
        if not isinstance(data, dict):
            return

        action = data.get("action")
        print(f"Sensors action {action}", flush=True)
        if not action:
            return
        
        if action in ("play", "stop", "volume_up", "volume_down"):
            if action == "stop":
                self._publish_music("stop")
                self.player_state["state"] = "stopped"
                return
            
            if action == "play":
                if not self.started_once:
                    self.pending_cmd = "play"
                    self.player_state["state"] = "playing"
                    self._event.set()
                    return

                self._publish_music("resume")
                self.player_state["state"] = "playing"
                return

            self._publish_music(action)
            return

        if action == "test":
            print("Traktuję poprzednią piosenkę jako skończoną i dodaję rating", flush=True)
            self._apply_rating_change(+1, "test_mode")
            self.player_state["state"] = "song_finished"
            self._event.set()
            return
        
        if action == "next":
            with self._pick_lock:
                if not self.pool:
                    self._refresh_pool(verbose=False)

                sid = self._pick_next_song_id()
                if sid is None:
                    print("brak kolejnego utworu", flush=True)
                    return

                self._publish_selected_song(sid, cmd="next")
                self.song_counter += 1
                self.player_state["state"] = "playing"
            return
        
        if action == "prev":
            if self.previous_song_id is None:
                print("brak poprzedniej piosenki", flush=True)
                return
            
            self._publish_selected_song(self.previous_song_id, cmd="prev")
            print(f"Odtwarzam poprzednią piosenkę (ID: {self.previous_song_id})", flush=True)
            return

        self._publish_music(action, source=data.get("source"), timestamp=data.get("timestamp"))

    def _handle_music_topic(self, data: Dict[str, Any]):
        if not isinstance(data, dict):
            return

        action = data.get("action")
        if action in ("add_song", "add_songs"):
            self._receive_and_save_songs_payload(data)
            return

        cmd = data.get("cmd")
        if cmd is not None:
            return

    def _publish_music(self, cmd: str, filepath: Optional[str] = None, song_id: Optional[int] = None, **extra):
        payload: Dict[str, Any] = {"cmd": cmd, **extra}
        if filepath is not None:
            payload["filepath"] = filepath
        if song_id is not None:
            payload["song_id"] = song_id

        self.client.publish(TOPIC_MUSIC, json.dumps(payload), qos=self.qos)
        print(f"{payload}", flush=True)

    def _publish_selected_song(self, song_id: int, cmd: str = "play"):
        self.previous_song_id = self.last_song_id
        self.last_song_id = song_id
        song = db.get_song_by_id(song_id)
        if not song:
            print(f"nie znaleziono song_id={song_id}", flush=True)
            return
        filepath = song[-1]
        self._publish_music(cmd, filepath=filepath, song_id=song_id)
        self.started_once = True

    def _reset_sequence(self):
        print(f"\nRESET sekwencji! (było {self.song_counter} piosenek, trend: {self.current_trend})", flush=True)
        self.song_counter = 0
        self.used_song_ids.clear()
        self.current_trend = None
        self.current_trend_counter = 0
        self.pool = []
        print(f"Sekwencja zresetowana\n", flush=True)

    def _refresh_pool(self, verbose: bool = False):
        print(f"Odświeżanie puli piosenek...", flush=True)
        self.pool = algorithm.simple_algorithm(verbose=verbose)
        print(f"Pula odświeżona - {len(self.pool)} piosenek dostępnych", flush=True)

    def _softmax_pick(self, candidates: List[Tuple[tuple, float]]) -> Tuple[Tuple[tuple, float], List[Tuple[tuple, float]]]:
        ratings = [r for (_, r) in candidates]
        m = max(ratings)
        weights = [math.exp((r - m) / self.T) for r in ratings]
        sum_weights = sum(weights)
        probabilities = [w / sum_weights for w in weights]
        
        idx = random.choices(range(len(candidates)), weights=weights, k=1)[0]
        picked = candidates[idx]
        rest = candidates[:idx] + candidates[idx + 1 :]
        
        picked_song = picked[0]
        picked_rating = picked[1]
        
        candidates_with_prob = [(candidates[i], probabilities[i]) for i in range(len(candidates))]
        candidates_with_prob.sort(key=lambda x: x[1], reverse=True)
        
        print(f"\nROZKŁAD SOFTMAX (T={self.T}):", flush=True)
        print(f"{'─'*110}", flush=True)
        print(f"{'Lp.':<4} {'Prawdopod.':<12} {'Rating':<8} {'Artist - Title':<70} {'Status':<12}", flush=True)
        print(f"{'─'*110}", flush=True)
        
        for i, ((song_tuple, rating), prob) in enumerate(candidates_with_prob[:5], 1):
            artist = song_tuple[2]
            title = song_tuple[1]
            status = "WYBRANY" if song_tuple[0] == picked_song[0] else ""
            print(f"{i:<4} {prob*100:>9.2f}% {rating:>7.2f} {f'{artist} - {title}':<70} {status:<12}", flush=True)
        
        print(f"{'─'*110}\n", flush=True)
        
        return picked, rest

    def _pick_next_song_id(self) -> Optional[int]:
        if not self.pool:
            print(f"Pula jest pusta!", flush=True)
            return None

        if self.current_trend is not None:
            if self.current_trend:
                same_genre = [s for s in self.pool if s[0][6] == self.current_trend]
                print(f"Kontynuuję trend: '{self.current_trend}' ({self.current_trend_counter}/{self.trend_limit})", flush=True)
                print(f"Znalezione piosenki w tym gatunku: {len(same_genre)}", flush=True)
                
                for candidate in same_genre:
                    cid = candidate[0][0]
                    if cid not in self.used_song_ids:
                        song_info = candidate[0]
                        print(f"Wybrałem z trendu: {song_info[2]} - {song_info[1]}", flush=True)
                        
                        self.pool = [s for s in self.pool if s[0][0] != cid]
                        self.used_song_ids.add(cid)

                        self.current_trend_counter += 1
                        if self.current_trend_counter >= self.trend_limit:
                            print(f"Trend '{self.current_trend}' skończył się (limit {self.trend_limit} osiągnięty)", flush=True)
                            self.current_trend = None
                            self.current_trend_counter = 0
                        return cid
                
                if not same_genre:
                    print(f"Brak dostępnych piosenek w trendzie '{self.current_trend}'", flush=True)
                    self.current_trend = None
                    self.current_trend_counter = 0

        remaining = [s for s in self.pool if s[0][0] not in self.used_song_ids]
        if not remaining:
            print(f"Brak pozostałych piosenek do wyboru!", flush=True)
            return None

        print(f"Wybieranie z {len(remaining)} pozostałych piosenek (bez trendu)...", flush=True)
        picked, _ = self._softmax_pick(remaining)
        sid = picked[0][0]

        self.pool = [s for s in self.pool if s[0][0] != sid]
        self.used_song_ids.add(sid)

        return sid

    def _apply_rating_change(self, delta: int, reason: str):
        sid = self.last_song_id
        if sid is None:
            print(f"brak last_song_id, ignoruję {reason}", flush=True)
            return

        song = db.get_song_by_id(sid)
        if not song:
            print(f"nie znaleziono ID={sid}", flush=True)
            return

        old = song[4]
        new = old + delta
        db.add_rating(sid, new)

        print(f"{reason}: id={sid} {song[2]} - {song[1]} {old} -> {new}", flush=True)

        self._refresh_pool(verbose=False)
        self._print_full_queue()

    def _print_full_queue(self):
        print("\nNowa kolejka:", flush=True)
        for i, (song, tr) in enumerate(self.pool, start=1):
            print(f"{i:02d}. {tr:.2f} | id={song[0]} | {song[2]} - {song[1]} | rating={song[4]}", flush=True)
        print("", flush=True)

    def _consume_pending_cmd(self) -> str:
        cmd = self.pending_cmd
        self.pending_cmd = "play"
        return cmd
    
    def _calculate_limits(self):
        try:
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            c.execute('SELECT COUNT(*) FROM songs')
            total_songs = c.fetchone()[0]
            conn.close()
            
            if total_songs == 0:
                print("Brak piosenek w bazie, używam domyślnych limitów", flush=True)
                self.sequence_limit = 30
                self.trend_limit = 2
                return
            
            if total_songs < 300:
                self.sequence_limit = 30
            else:
                self.sequence_limit = max(30, int(total_songs * 0.10))
            
            self.trend_limit = max(2, int(total_songs * 0.05))
            
            print(f"Obliczone limity dla {total_songs} piosenek:", flush=True)
            print(f"sequence_limit = {self.sequence_limit}", flush=True)
            print(f"trend_limit = {self.trend_limit}\n", flush=True)
            
        except Exception as e:
            print(f"Błąd obliczania limitów: {e}", flush=True)
            self.sequence_limit = 30
            self.trend_limit = 2
    
    def _update_genres_from_spotify(self):
        try:
            print("\nRozpoczynam aktualizację gatunków ze Spotify...", flush=True)
            
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()
            
            c.execute('SELECT id, title, artist, filepath FROM songs')
            songs = c.fetchall()
            
            if not songs:
                print("Brak piosenek w bazie danych", flush=True)
                conn.close()
                return
            
            print(f"Znaleziono {len(songs)} piosenek do przetworzenia", flush=True)
            
            c.execute('''
                SELECT DISTINCT a.artist 
                FROM artist a 
                JOIN artist_genres ag ON a.id = ag.artist_id
            ''')
            artists_with_genres = set(row[0] for row in c.fetchall())
            
            if artists_with_genres:
                print(f"{len(artists_with_genres)} artystów ma już gatunki w bazie", flush=True)
            
            songs_to_fetch = [song for song in songs if song[2] not in artists_with_genres]
            
            if not songs_to_fetch:
                print("Wszyscy artyści mają już zapisane gatunki, pomijam Spotify API", flush=True)
                conn.close()
                return
            
            print(f"Pobieram gatunki dla {len(songs_to_fetch)} piosenek z Spotify", flush=True)
            
            songs_data = [(song[3], song[2], song[1]) for song in songs_to_fetch]
            artist_genres_map = spotifyscript.check_genres(songs_data=songs_data)
            
            artists_added = 0
            genres_added = 0
            relationships_added = 0
            artists_without_genres = 0
            
            for filepath, (artist_name, genres) in artist_genres_map.items():
                if not artist_name:
                    continue
                
                c.execute('INSERT OR IGNORE INTO artist (artist) VALUES (?)', (artist_name,))
                c.execute('SELECT changes() FROM artist')
                if c.fetchone()[0] > 0:
                    artists_added += 1
                
                c.execute('SELECT id FROM artist WHERE artist = ?', (artist_name,))
                artist_id = c.fetchone()[0]
                
                if not genres:
                    artists_without_genres += 1
                    c.execute('INSERT OR IGNORE INTO genres (genre) VALUES (?)', ('brak',))
                    c.execute('SELECT id FROM genres WHERE genre = ?', ('brak',))
                    genre_id = c.fetchone()[0]
                    
                    c.execute('INSERT OR IGNORE INTO artist_genres (artist_id, genre_id) VALUES (?, ?)', 
                             (artist_id, genre_id))
                    c.execute('UPDATE songs SET genre = ? WHERE filepath = ?', ('brak', str(filepath)))
                    continue
                
                main_genre = genres[0]
                c.execute('UPDATE songs SET genre = ? WHERE filepath = ?', (main_genre, str(filepath)))
                
                for genre in genres:
                    c.execute('INSERT OR IGNORE INTO genres (genre) VALUES (?)', (genre,))
                    c.execute('SELECT changes() FROM genres')
                    if c.fetchone()[0] > 0:
                        genres_added += 1
                    
                    c.execute('SELECT id FROM genres WHERE genre = ?', (genre,))
                    genre_id = c.fetchone()[0]
                    
                    c.execute('INSERT OR IGNORE INTO artist_genres (artist_id, genre_id) VALUES (?, ?)', 
                             (artist_id, genre_id))
                    c.execute('SELECT changes() FROM artist_genres')
                    if c.fetchone()[0] > 0:
                        relationships_added += 1
            
            conn.commit()
            conn.close()
            
            print(f"Zaktualizowano gatunki:", flush=True)
            print(f"Artystów dodano: {artists_added}", flush=True)
            print(f"Gatunków dodano: {genres_added}", flush=True)
            print(f"Powiązań artysta-gatunek: {relationships_added}", flush=True)
            if artists_without_genres > 0:
                print(f"Artystów bez gatunków (oznaczono 'brak'): {artists_without_genres}", flush=True)
            print("", flush=True)
            
        except Exception as e:
            print(f"Błąd podczas aktualizacji gatunków: {e}", flush=True)
    
    def _receive_and_save_songs_payload(self, data: Dict[str, Any]):
        try:
            conn = sqlite3.connect(DB_PATH)
            c = conn.cursor()

            if data.get("action") == "add_song":
                title = data.get("title")
                artist = data.get("artist")
                length = data.get("length")
                filepath = data.get("filepath")

                c.execute('SELECT id FROM songs WHERE filepath = ?', (filepath,))
                existing = c.fetchone()
                
                if existing:
                    print(f"Już istnieje: {artist} - {title}", flush=True)
                else:
                    c.execute("""
                        INSERT INTO songs
                        (title, artist, length, rating, filepath, genre)
                        VALUES (?, ?, ?, 0, ?, NULL)
                    """, (title, artist, length, filepath))
                    print(f"Dodano: {artist} - {title}", flush=True)

            elif data.get("action") == "add_songs":
                songs = data.get("songs", [])
                added_count = 0
                skipped_count = 0

                for song in songs:
                    title = song.get("title")
                    artist = song.get("artist")
                    length = song.get("length")
                    filepath = song.get("filepath")

                    c.execute('SELECT id FROM songs WHERE filepath = ?', (filepath,))
                    existing = c.fetchone()
                    
                    if existing:
                        skipped_count += 1
                    else:
                        c.execute("""
                            INSERT INTO songs
                            (title, artist, length, rating, filepath, genre)
                            VALUES (?, ?, ?, 0, ?, NULL)
                        """, (title, artist, length, filepath))
                        added_count += 1

                print(f"Zsynchronizowano {added_count}/{len(songs)} piosenek (pominięto {skipped_count} duplikatów)", flush=True)

            conn.commit()
            conn.close()

            self._update_genres_from_spotify()
            self._calculate_limits()
            self._refresh_pool(verbose=False)

        except Exception as e:
            print(f"Błąd zapisu: {e}", flush=True)

    def _run(self):
        while not self._shutdown.is_set():
            self._event.wait(timeout=0.5)
            if self._shutdown.is_set():
                break
            if not self._event.is_set():
                continue
            self._event.clear()

            state = self.player_state.get("state")
            print(f"Stan playera: {state}, Licznik: {self.song_counter}/{self.sequence_limit}", flush=True)

            if state == "playing" and self.song_counter == 0:
                print(f"START nowej sekwencji!", flush=True)
                if not self.pool:
                    self._refresh_pool()
                sid = self._pick_next_song_id()
                if sid is None:
                    continue
                self._publish_selected_song(sid, cmd=self._consume_pending_cmd())
                self.song_counter = 1
                self.player_state["state"] = "playing"
                continue

            if self.song_counter >= self.sequence_limit:
                if state in ("song_finished", "skipped"):
                    print(f"Osiągnięto limit sekwencji ({self.sequence_limit}), resetuję...", flush=True)
                    self._reset_sequence()
                    self._refresh_pool()
                    sid = self._pick_next_song_id()
                    if sid is None:
                        continue
                    self._publish_selected_song(sid, cmd=self._consume_pending_cmd())
                    self.song_counter = 1
                    self.player_state["state"] = "playing"
                continue

            if state in ("song_finished", "skipped"):
                print(f"Następna piosenka (licznik: {self.song_counter}/{self.sequence_limit})", flush=True)
                
                if state == "song_finished" and self.song_counter == 1 and self.current_trend is None:
                    if self.last_song_id:
                        last_song = db.get_song_by_id(self.last_song_id)
                        if last_song and last_song[5]:
                            self.current_trend = last_song[5]
                            self.current_trend_counter = 0
                            print(f"Nowy trend ustawiony po pierwszej piosence: '{self.current_trend}'", flush=True)
                
                if state == "skipped":
                    if self.current_trend:
                        print(f"Resetuję trend '{self.current_trend}' z powodu skip", flush=True)
                    self.current_trend = None
                    self.current_trend_counter = 0
                
                sid = self._pick_next_song_id()
                if sid is None:
                    self.song_counter = self.sequence_limit
                    continue
                self._publish_selected_song(sid, cmd=self._consume_pending_cmd())
                self.song_counter += 1
                self.player_state["state"] = "playing"
                continue


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--broker-host", default=os.getenv("BROKER_HOST", "localhost"))
    ap.add_argument("--broker-port", type=int, default=int(os.getenv("BROKER_PORT", "1883")))
    args = ap.parse_args()

    client = AlgoClient(broker_host=args.broker_host, broker_port=args.broker_port)
    try:
        client.start()
    except KeyboardInterrupt:
        client.stop()


if __name__ == "__main__":
    main()