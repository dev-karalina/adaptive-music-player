import random
import math
import db

def simple_algorithm(verbose: bool = True):
    songs = db.get_all_songs()
    
    if not songs:
        if verbose:
            print("Brak piosenek w bazie danych", flush=True)
        return []
    
    sum_rating = 0
    for song in songs:
        sum_rating += song[4]
    average_rating = sum_rating / len(songs)
    
    if verbose:
        print(f"Średni rating: {average_rating:.2f}", flush=True)
        print(f"Piosenki do przetworzenia: {len(songs)}", flush=True)
    
    songs_with_rating = [(song, song[4]) for song in songs]
    
    songs_with_rating.sort(key=lambda x: x[1], reverse=True)
    
    if verbose:
        print(f"\n[ALGO] 🎵 Kolejka utworów (TOP 5):")
        for song, rating in songs_with_rating[:5]:
            print(f"   {rating:.1f} - {song[2]} - {song[1]}")
        print()
    
    return songs_with_rating


def weather_algorithm(verbose: bool = True):
    return simple_algorithm(verbose=verbose)

def softmax(songs_with_ratings, T):
    probability = {}
    
    exp_values = []
    for i, (song_data, temp_rating) in enumerate(songs_with_ratings):
        exp_val = math.exp(temp_rating / T)
        exp_values.append(exp_val)
        probability[i] = exp_val
    
    sum_exp = sum(exp_values)
    
    for i in probability:
        probability[i] = probability[i] / sum_exp
    
    print(f"\n{'='*80}")
    print(f"PRAWDOPODOBIEŃSTWA WYBORU PIOSENEK (SOFTMAX):")
    print(f"{'='*80}")
    print(f"Temperatura T = {T}")
    print(f"\nTop 5 prawdopodobieństw:")
    for i, (song_data, temp_rating) in enumerate(songs_with_ratings[:5]):
        print(f"[{i}] {song_data[2]} - {song_data[1]}")
        print(f"Rating: {temp_rating}, Prawdopodobieństwo: {probability[i]:.4f} ({probability[i]*100:.2f}%)")
    print(f"{'='*80}\n")
    
    first_song_index = random.choices(range(len(songs_with_ratings)), weights=probability.values(), k=1)[0]
    first_song = songs_with_ratings[first_song_index]
    
    print(f"Wylosowana piosenka:")
    print(f"{first_song[0][2]} - {first_song[0][1]}")
    print(f"Rating: {first_song[1]}, Prawdopodobieństwo wyboru: {probability[first_song_index]:.4f}")
    
    songs_with_ratings.pop(first_song_index)
    
    return first_song, songs_with_ratings