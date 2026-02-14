import vlc
import paho.mqtt.client as mqtt
import time
import os
import threading
import json
import signal
import db

BROKER_HOST = "172.20.10.2"
BROKER_PORT = 1883
TOPIC_PLAYER = "player"
TOPIC_MUSIC  = "music"

instance = vlc.Instance()
player = instance.media_player_new()

current_song_filepath = None
current_song_id = None
song_was_playing = False
song_completed = False
is_playing = False
current_volume = 50
shutdown_event = threading.Event()

def send_command(cmd: str, position=None):
    payload_obj = {"cmd": cmd}
    if current_song_id is not None:
        payload_obj["song_id"] = current_song_id
    if position is not None:
        payload_obj["position"] = position
    payload = json.dumps(payload_obj)
    mqtt_client.publish(TOPIC_PLAYER, payload, qos=1)
    print(f"[TX {TOPIC_PLAYER}] {payload}")

def load_db():
    db.create_db()
    db.load_songs_to_db_from_folder()

def sync_songs_to_mqtt():
    songs_folder = os.path.join(os.path.dirname(__file__), "songs")
    
    if not os.path.exists(songs_folder):
        print(f"Folder {songs_folder} nie istnieje")
        return
    
    audio_extensions = ('.mp3', '.wav', '.ogg', '.flac', '.m4a', '.aac')
    songs_data = []
    
    print(f"\nSkanowanie folderu: {songs_folder}")
    
    for filename in os.listdir(songs_folder):
        if filename.lower().endswith(audio_extensions):
            filepath = os.path.join(songs_folder, filename)
            
            name_without_ext = os.path.splitext(filename)[0]
            if ' - ' in name_without_ext:
                artist, title = name_without_ext.split(' - ', 1)
            else:
                artist = "Nieznany"
                title = name_without_ext
            
            length = None
            try:
                from mutagen import File
                audio = File(filepath)
                if audio is not None and audio.info is not None:
                    length = int(audio.info.length)
            except Exception as e:
                print(f"Nie można odczytać długości dla {filename}: {e}")
            
            songs_data.append({
                "title": title.strip(),
                "artist": artist.strip(),
                "length": length,
                "filepath": filepath
            })
    
    if not songs_data:
        print("Nie znaleziono piosenek do synchronizacji")
        return
    
    payload = {
        "action": "add_songs",
        "songs": songs_data
    }
    
    mqtt_client.publish(TOPIC_MUSIC, json.dumps(payload), qos=1)
    print(f"Wysłano {len(songs_data)} piosenek do synchronizacji przez MQTT")
    print(f"Topic: {TOPIC_MUSIC}")
    
    for song in songs_data[:3]:
        print(f"{song['artist']} - {song['title']}")
    if len(songs_data) > 3:
        print(f"... i {len(songs_data) - 3} więcej")

def play_song_by_filepath(filepath: str, song_id: int = None):
    global current_song_filepath, is_playing, song_was_playing, song_completed, current_song_id
    
    if not os.path.exists(filepath):
        print(f"Plik nie istnieje: {filepath}")
        return
    
    media = instance.media_new(filepath)
    player.set_media(media)
    player.play()
    current_song_filepath = filepath
    current_song_id = song_id
    is_playing = True
    song_was_playing = True
    song_completed = False
    
    if song_id:
        song_data = db.get_song_by_id(song_id)
        if song_data:
            print(f"Odtwarzanie: {song_data[2]} - {song_data[1]} (Rating: {song_data[4]})")
        else:
            print(f"Odtwarzanie: {os.path.basename(filepath)} (ID: {song_id})")
    else:
        print(f"Odtwarzanie: {os.path.basename(filepath)}")

def monitor_song_end():
    global is_playing, song_was_playing, song_completed, current_song_filepath
    while not shutdown_event.is_set():
        time.sleep(1)
        if is_playing and player.get_state() == vlc.State.Ended:
            if song_was_playing and not song_completed and current_song_filepath:
                song_completed = True
                send_command("song_finished")
                is_playing = False
                song_was_playing = False
        
def skip_current_song():
    global is_playing, song_was_playing, song_completed, current_song_filepath
    if not current_song_filepath or not is_playing:
        print("Brak aktywnego utworu do skipnięcia")
        return
    pos = None
    try:
        pos = float(player.get_position())
    except Exception:
        pos = None
    
    if pos is not None and pos < 0.1:
        print("Skipnięto bardzo wcześnie (<10%) - algorytm zmniejszy rating")
    
    player.stop()
    is_playing = False
    song_was_playing = False
    song_completed = False
    send_command("skipped", position=pos)
    print("Oczekiwanie na następną piosenkę z algorytmu...")

def handle_music_command(data: dict):
    global is_playing, current_volume
    
    cmd = data.get("cmd")
    filepath = data.get("filepath")
    song_id = data.get("song_id")
    
    if cmd in ("next", "play", "prev"):
        if filepath:
            print(f"Komenda: {cmd.upper()} - otrzymano filepath")
            play_song_by_filepath(filepath, song_id)
        else:
            print(f"Komenda {cmd} bez filepath")
    
    elif cmd == "stop":
        print("Komenda: STOP")
        if is_playing:
            player.stop()
            is_playing = False
            print("Zatrzymano")
    
    elif cmd == "resume":
        print("Komenda: RESUME")
        if not is_playing and current_song_filepath:
            player.play()
            is_playing = True
            print("Wznowiono odtwarzanie")
    
    elif cmd == "volume_up":
        current_volume = min(100, current_volume + 5)
        player.audio_set_volume(current_volume)
        print(f"Głośność: {current_volume}%")
    
    elif cmd == "volume_down":
        current_volume = max(0, current_volume - 5)
        player.audio_set_volume(current_volume)
        print(f"Głośność: {current_volume}%")
    
    elif cmd == "test":
        print("Komenda: TEST - odtwarzam następną (rating już obsłużony przez algo_client)")
        if is_playing:
            player.stop()
            is_playing = False
        if filepath:
            play_song_by_filepath(filepath, song_id)
        else:
            print(f"Test bez filepath")
    
    else:
        print(f"Nieznana komenda: {cmd}")

def on_connect(client, userdata, flags, rc, properties=None):
    if rc == 0:
        print(f"Połączono z brokerem MQTT {BROKER_HOST}:{BROKER_PORT}")
        result, mid = client.subscribe(TOPIC_MUSIC, qos=1)
        if result == mqtt.MQTT_ERR_SUCCESS:
            print(f"Subskrybowano topic: {TOPIC_MUSIC}")
        else:
            print(f"Błąd subskrypcji {TOPIC_MUSIC}, kod: {result}")
    else:
        print(f"Błąd połączenia MQTT rc={rc}")

def on_message(client, userdata, msg):
    raw_payload = msg.payload.decode("utf-8", errors="ignore")
    print(f"[RX {msg.topic}] {raw_payload}")
    
    if msg.topic == TOPIC_MUSIC:
        try:
            data = json.loads(raw_payload)
            if isinstance(data, dict):
                handle_music_command(data)
            else:
                print(f"Nieoczekiwany format wiadomości: {data}")
        except json.JSONDecodeError as e:
            print(f"Nie udało się zdekodować JSON: {e}")

def console_input_loop():
    print("Dostępne komendy: play, pause, skip, quit")
    while not shutdown_event.is_set():
        try:
            cmd = input().strip().lower()
        except EOFError:
            cmd = "quit"
        if cmd == "play":
            send_command("play")
            if not is_playing and current_song_filepath:
                player.play()
                print("Wznowiono lokalne odtwarzanie")
        elif cmd == "pause":
            if is_playing:
                player.pause()
                print("Pauza")
                send_command("pause")
            else:
                player.play()
                print("Wznowiono")
                send_command("play")
        elif cmd == "skip":
            skip_current_song()
        elif cmd == "quit":
            shutdown_event.set()
            break
        else:
            print("Nieznana komenda (użyj: play, pause, skip, quit)")

def handle_sigint(sig, frame):
    print("\nCtrl+C – zamykanie headless playera...")
    shutdown_event.set()
signal.signal(signal.SIGINT, handle_sigint)

def main():
    global mqtt_client
    mqtt_client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    mqtt_client.on_connect = on_connect
    mqtt_client.on_message = on_message
    mqtt_client.connect(BROKER_HOST, BROKER_PORT, 60)
    mqtt_client.loop_start()
    print("\n Synchronizacja bazy danych piosenek z maszyną wirtualną...")
    time.sleep(1)
    sync_songs_to_mqtt()
    
    player.audio_set_volume(current_volume)

    threading.Thread(target=monitor_song_end, daemon=True).start()
    threading.Thread(target=console_input_loop, daemon=True).start()

    print("Headless player uruchomiony.")
    print("Nasłuchiwanie na topic 'music' (komendy i utwory z algorytmu)")
    print("Możesz też użyć komend konsolowych: play, pause, skip, quit")
    try:
        while not shutdown_event.is_set():
            time.sleep(0.2)
    finally:
        print("Zamykanie...")
        if is_playing:
            player.stop()
        mqtt_client.loop_stop()
        mqtt_client.disconnect()
        print("Rozłączono z brokerem. Koniec.")

if __name__ == "__main__":
    main()
