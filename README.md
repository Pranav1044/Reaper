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
python tts_test.py
```

Stay quiet and do not say Reaper. Reaper should speak “Ok sir” out loud. The test keeps listening during and after the reply.

A pass is hearing “Ok sir” clearly, while Reaper is not detected from its own voice.



