#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include <ArduinoJson.h>
#include <time.h>

// --- Konfiguracja WiFi i MQTT ---
const char* WIFI_SSID = "PBL5saka";
const char* WIFI_PASS = "Grubarmata12345";
const char* MQTT_BROKER = "10.6.85.24";
const int   MQTT_PORT   = 1883;
const char* MQTT_TOPIC  = "sensors";

// --- Definicje Pinów ---
const int PIN_BTN_PLAYPAUSE = 13;
const int PIN_BTN_VOL_DOWN  = 14;
const int PIN_BTN_VOL_UP    = 27;
const int PIN_BTN_PREV      = 26;
const int PIN_BTN_NEXT      = 25;

bool isPlaying = false;
int currentVolume = 50; 

WiFiClient espClient;
PubSubClient client(espClient);

enum ButtonType { BTN_TOGGLE_PLAY, BTN_VOL_UP, BTN_VOL_DOWN, BTN_SIMPLE };

struct MusicButton {
    const int pin;
    ButtonType type;
    const char* actionName;
    int lastState;
    unsigned long lastDebounceTime;
};

// Konfiguracja przycisków
MusicButton buttons[] = {
    {PIN_BTN_PLAYPAUSE, BTN_TOGGLE_PLAY, "play",       HIGH, 0},
    {PIN_BTN_VOL_DOWN,  BTN_VOL_DOWN,    "volume_down", HIGH, 0},
    {PIN_BTN_VOL_UP,    BTN_VOL_UP,      "volume_up",   HIGH, 0},
    {PIN_BTN_PREV,      BTN_SIMPLE,      "prev",        HIGH, 0}, 
    {PIN_BTN_NEXT,      BTN_SIMPLE,      "next",        HIGH, 0}
};

const int BUTTON_COUNT = sizeof(buttons) / sizeof(buttons[0]);
const unsigned long DEBOUNCE_DELAY = 50;

// --- Funkcje pomocnicze ---
String getIsoTime() {
    struct tm timeinfo;
    if(!getLocalTime(&timeinfo)){
        return "1970-01-01T00:00:00";
    }
    char timeStringBuff[30];
    strftime(timeStringBuff, sizeof(timeStringBuff), "%Y-%m-%dT%H:%M:%S", &timeinfo);
    return String(timeStringBuff);
}

void setup_wifi() {
    delay(10);
    Serial.println();
    Serial.print("Laczenie z WiFi: ");
    Serial.println(WIFI_SSID);

    WiFi.mode(WIFI_STA);
    WiFi.begin(WIFI_SSID, WIFI_PASS);

    while (WiFi.status() != WL_CONNECTED) {
        delay(500);
        Serial.print(".");
    }

    Serial.println("\nWiFi polaczone");
    Serial.print("IP: ");
    Serial.println(WiFi.localIP());

    configTime(3600, 3600, "pool.ntp.org", "time.nist.gov");
    Serial.println("Oczekiwanie na synchronizacje czasu...");
    struct tm timeinfo;
    
    int retry = 0;
    while(!getLocalTime(&timeinfo) && retry < 20) {
        Serial.print(".");
        delay(500);
        retry++;
    }
    Serial.println("\nCzas zsynchronizowany");
}

void reconnect() {
    while (!client.connected()) {
        Serial.print("Laczenie z MQTT...");
        String clientId = "ESP32-Physical-";
        clientId += String(random(0xffff), HEX);
        
        if (client.connect(clientId.c_str())) {
            Serial.println("polaczono");
        } else {
            Serial.print("blad, rc=");
            Serial.print(client.state());
            delay(5000);
        }
    }
}

void publishAction(const char* action, bool includeVolume) {
    
    JsonDocument doc;

    doc["source"] = "esp32_physical"; 
    doc["action"] = action;
    
    if (includeVolume) {
        doc["volume"] = currentVolume;
    }
    
    doc["timestamp"] = getIsoTime();

    char buffer[256];
    serializeJson(doc, buffer);

    Serial.print("[PUB] ");
    Serial.println(buffer);
    client.publish(MQTT_TOPIC, buffer);
}

void setup() {
    Serial.begin(115200);
    
    for (int i = 0; i < BUTTON_COUNT; i++) {
        pinMode(buttons[i].pin, INPUT_PULLUP);
    }

    setup_wifi();
    client.setServer(MQTT_BROKER, MQTT_PORT);
}

void loop() {
    if (!client.connected()) {
        reconnect();
    }
    client.loop();

    // Obsługa przycisków
    for (int i = 0; i < BUTTON_COUNT; i++) {
        int reading = digitalRead(buttons[i].pin);

        if (reading != buttons[i].lastState) {
            buttons[i].lastDebounceTime = millis();
        }

        if ((millis() - buttons[i].lastDebounceTime) > DEBOUNCE_DELAY) {
            
        }
        
        if (reading == LOW && buttons[i].lastState == HIGH) {
             
             delay(20); 
             if(digitalRead(buttons[i].pin) == LOW) {
                
                const char* actionToSend = "";
                bool sendVolume = false;

                switch (buttons[i].type) {
                    case BTN_TOGGLE_PLAY:
                        isPlaying = !isPlaying;
                        actionToSend = isPlaying ? "play" : "stop";
                        break;

                    case BTN_VOL_UP:
                        currentVoluame += 5;
                        if (currentVolume > 100) currentVolume = 100;
                        actionToSend = "volume_up";
                        sendVolume = true;
                        break;

                    case BTN_VOL_DOWN:
                        currentVolume -= 5;
                        if (currentVolume < 0) currentVolume = 0;
                        actionToSend = "volume_down";
                        sendVolume = true;
                        break;

                    case BTN_SIMPLE:
                        actionToSend = buttons[i].actionName;
                        break;
                }

                publishAction(actionToSend, sendVolume);

                while(digitalRead(buttons[i].pin) == LOW) {
                    delay(10); 
                }
             }
        }
        
        buttons[i].lastState = reading;
    }
}