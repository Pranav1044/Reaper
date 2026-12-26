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

## Step 6: play a song on YouTube Music

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
copy config.example.json config.json
python spotify_test.py --check
python spotify_test.py
```

`music_service` stays `ytmusic` in `config.json`. Change it to `spotify` only when you want Spotify. `auto_skip_ads` stays `true` unless you turn ad skip off. Play does not need a Spotify or Google password.

`python spotify_test.py --check` runs the automated checks. `python spotify_test.py --experiment` finds a YouTube Music song for 5 songs, prints the chosen song, artist, and watch URL, and opens each URL in the default browser. `python spotify_test.py --controls` tests pause, resume, next, and previous with YouTube Music. `python spotify_test.py --ads` plays one song and watches for a real ad. `python spotify_test.py --ad-buttons` prints the browser window title and the button names Windows can see. `python spotify_test.py --ad-capture` logs the media session and YouTube Music page elements until Ctrl+C. The microphone test needs internet. Press Enter, then say one play command that starts with Reaper, such as `Reaper play song Liggi` or `Reaper Liggi gaana chalao`. If no song is named, Reaper asks `Kaunsa gaana, sir?`. If the song is not saved, Reaper asks which artist. Reaper opens the matching YouTube Music watch URL. When an ad starts, Reaper says `Abhi ad chal raha hai` once and presses YouTube's Skip button when it appears. Unskippable ads play fully. Pause, resume, next, and previous use Windows media keys. Say `Reaper stop` or press Ctrl+C to stop.

A pass is the requested song opening on YouTube Music in the default browser, and a skippable ad being skipped only with YouTube's own Skip button.

## Step 7: playback controls

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python controls_test.py --check
python controls_test.py --live
python controls_test.py
```

`python controls_test.py --check` runs the automated routing and control cases. It does not need a Spotify or Google login.

`python controls_test.py --live` opens Believer on YouTube Music, then pauses, pauses again, resumes, skips next, and goes previous. If the song does not autoplay, the test presses Play. Pause must leave a paused song paused. Resume must leave a playing song playing.

The microphone test needs internet. The test script may still ask you to press Enter before a command. Play a song first, then say one control command that starts with Reaper, such as `Reaper pause the song`, `Reaper gaana roko`, `Reaper resume`, `Reaper gaana wapas chalao`, `Reaper next song`, `Reaper agla gaana`, `Reaper previous song`, or `Reaper pichla gaana`. If Reaper asks a question, including `Kaunsa gaana, sir?` or which artist, answer immediately. Do not press Enter and do not say Reaper. Say the artist name, `first`, `pehla`, `pehle wala`, `second`, `doosra`, or `doosre wala`. `Cancel` or `rehne do` cancels. If the answer is unclear, Reaper asks once more. After 8 seconds of silence, it stops waiting. Ask for the same song again: the second play should start without asking. `Reaper galat gaana` or `Reaper artist badlo` forgets that song, stops it, and asks again without offering the rejected artist first. `Reaper ye gaana bhool jao`, `Reaper forget song Hope`, or `Reaper Hope bhool jao` deletes the saved song. Say `Reaper stop` or press Ctrl+C to stop.

Song memory: the first request for an unsaved song asks which artist. After that song opens, the choice is saved in `cache/song_memory.json`, which is gitignored. The next request plays the saved song. `Play <song> by <artist>` updates the saved choice. `Reaper galat gaana` or `Reaper artist badlo` forgets that song, stops it, and asks again without offering the rejected artist first. `Reaper ye gaana bhool jao`, `Reaper forget song Hope`, or `Reaper Hope bhool jao` deletes the saved song.

A pass is pause, resume, next, and previous working by voice, in English and Hinglish, on the song that is playing. The which-one answer also works with no Enter and no Reaper. The first play of an unsaved song asks, and the second play does not.

## Step 8: silent auto-start

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python reaper_test.py --check
.\.venv\Scripts\pythonw.exe reaper.py
```

`python reaper_test.py --check` runs the automated checks. It does not need a microphone and does not create a scheduled task.

The main app listens for `Reaper` with the offline detector. Do not press Enter. No console window should appear. `pythonw.exe` does not show under Task Manager Apps. Open Details and look for `pythonw.exe`. If it is missing, Reaper is not running. Check `logs/reaper.log`. Say a command in the same sentence, or say `Reaper`, pause, then say the command. Follow-up questions still need no Enter and no `Reaper`.

`Reaper band ho jao`, `Reaper stop`, `Reaper so jao`, or `Reaper sleep` puts Reaper to sleep. It says `Ji sir, main so rahi hoon` and then ignores everything except a wake-up command. `Reaper shuru ho jao`, `Reaper start`, `Reaper jaag jao`, or `Reaper on` wakes it and it says `Ji sir, main sun rahi hoon`. `Reaper bilkul band ho jao`, `Reaper exit`, or `Reaper off` closes it.

Wake sensitivity is in `config.json`: `wake_min_confidence`, `wake_min_speech_ms`, and `wake_min_peak`. Rejected wake-ups are written to `logs/reaper.log` as `false_wake`. Errors go to that log. Important errors are spoken. If no valid command follows, Reaper stays silent.

Auto-start is not turned on until you approve it. After approval, `python autostart.py --install` creates a Task Scheduler task named `Reaper` that starts `pythonw.exe` at login. `python autostart.py --remove` deletes that task.

A pass is: 5 minutes of normal talking and music with no response, then sleep, wake, and exit. Report any false trigger or missed command from `logs/reaper.log`.






