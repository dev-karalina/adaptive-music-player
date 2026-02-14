import json
import time
from datetime import datetime
import paho.mqtt.client as mqtt

BROKER_HOST = "localhost"
BROKER_PORT = 1883
TOPIC_SENSORS = "sensors"

try:
	import msvcrt
	WINDOWS = True
except ImportError:
	WINDOWS = False

def iso_now():
	return datetime.now().isoformat(timespec="seconds")

class SensorEmulator:
	def __init__(self):
		self.client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
		self.playing = False
		self.volume = 50

	def connect(self):
		self.client.connect(BROKER_HOST, BROKER_PORT, 60)
		self.client.loop_start()
		print(f"Połączono z MQTT brokerem {BROKER_HOST}:{BROKER_PORT}")

	def disconnect(self):
		self.client.loop_stop()
		self.client.disconnect()
		print("Rozłączono z brokerem – emulator zakończony.")

	def publish_action(self, action: str):
		payload = {
			"source": "keyboard_emulator",
			"action": action,
			"timestamp": iso_now()
		}
		if action in ("volume_up", "volume_down"):
			payload["volume"] = self.volume
		data = json.dumps(payload)
		self.client.publish(TOPIC_SENSORS, data, qos=0)
		print(f"[PUB {TOPIC_SENSORS}] {data}")

	def handle_key(self, ch: str):
		if ch == 'z':
			self.playing = not self.playing
			action = "play" if self.playing else "stop"
			self.publish_action(action)
		elif ch == 'x':
			self.publish_action("next")
		elif ch == 'a':
			self.publish_action("prev")
		elif ch == 't':
			self.publish_action("test")
		elif ch == 'c':
			self.volume = min(100, self.volume + 5)
			self.publish_action("volume_up")
		elif ch == 'v':
			self.volume = max(0, self.volume - 5)
			self.publish_action("volume_down")
		elif ch == 'q':
			return False
		return True

	def run(self):
		self.connect()
		print("\n===== SENSOR EMULATOR START =====")
		print("Klawisze: z=play/stop x=next a=prev t=test c=vol+ v=vol- q=quit")
		print("=================================\n")
		try:
			if WINDOWS:
				while True:
					if msvcrt.kbhit():
						raw = msvcrt.getch()
						try:
							ch = raw.decode('utf-8').lower()
						except Exception:
							ch = ''
						if ch:
							cont = self.handle_key(ch)
							if not cont:
								break
					time.sleep(0.05)
			else:
				while True:
					ch = input().strip().lower()[:1]
					if not ch:
						continue
					cont = self.handle_key(ch)
					if not cont:
						break
		except KeyboardInterrupt:
			print("\nCtrl+C – kończę emulator.")
		finally:
			self.disconnect()


if __name__ == "__main__":
	SensorEmulator().run()

