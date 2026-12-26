# Reaper

Windows voice assistant. Phase 1 is built one confirmed step at a time.

## Step 1: microphone test

```powershell
git clone https://github.com/Pranav1044/Reaper.git
cd Reaper
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python mic_test.py
```

A pass is a spoken sentence played back clearly, at a normal listening level.

## Step 2: wake word

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python wake_test.py
```

The first run downloads the offline English and Hindi Vosk models. Say “Reaper” a few times, then talk normally in English or Hindi without saying Reaper. Press Ctrl+C to stop.

A pass is “Reaper” printed as DETECTED, while ordinary speech is ignored.

## Step 3: speech to text

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python stt_test.py
```

This step needs internet. Press Enter, then say one English or Hinglish command, including a song name. The test prints every `en-IN` and `hi-IN` alternative, without translating the heard text. Press Ctrl+C to stop.

A pass is English and Hinglish commands, with song names, coming out usably. Check whether a misheard song name still appears in one of the alternatives.

## Step 4: voice replies

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy config.example.json config.json
python tts_test.py
```

Paste your Gemini API key into `config.json` on the `"gemini_api_key": ""` line, between the quotes. If that line is missing, run `python tts_test.py` once and it will add the line. You can also paste the key when the test asks for it. `config.json` is gitignored. Get a key from https://aistudio.google.com/apikey.


The test uses the Gemini voice in `config.json`. The default is `Laomedeia`. It caches one version of each common reply, then speaks `Ji sir, abhi chalati hoon!`, `Ho gaya sir!`, and one live line with a song name. Extra cached variations are saved after playback. If Gemini hangs or fails, the test times out and uses edge-tts or pyttsx3. To change the voice later, edit `tts_voice` in `config.json`.

A pass is a cheerful, natural Hinglish reply, while Reaper is not detected from its own voice.

## Step 5: intent routing

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python intent_test.py
```

This step needs internet for speech recognition. The command phrases, fillers, wake-word mishearings, and replies live in `commands.json`. Run `python intent_test.py --check` for the automated cases. For the microphone test, press Enter, then say one English or Hinglish command that starts with Reaper. The test prints the matched intent. English and Hinglish pairs should print the same intent. This step does not play Spotify. Press Ctrl+C to stop.

A pass is English and Hinglish phrases reaching the same action. Next, previous, pause, and resume win over play. A play command with no song asks `Kaunsa gaana, sir?`. A command with no wake word is ignored.

## Step 6: Spotify search and play

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy config.example.json config.json
python spotify_test.py --check
python spotify_test.py
```

Sign in to the Spotify desktop app first. Premium is not required. `spotify_use_web_api` stays `false` in `config.json` unless you turn the Web API back on later.

`python spotify_test.py --check` runs the automated checks and does not need Spotify keys. `python spotify_test.py --experiment` tries 5 songs and prints how many the window title confirmed. The microphone test needs internet. Press Enter, then say one play command that starts with Reaper, such as `Reaper play song Liggi` or `Reaper Liggi gaana chalao`. Reaper opens Spotify search and tries to start the first song. It says the song started only if the window title confirms it. If it cannot start, it says `Sir, search khol diya hai, aap play daba do`. Pause, resume, next, and previous use Windows media keys. Press Ctrl+C to stop.

A pass is the requested song playing in the Spotify desktop app, confirmed by the window title.






