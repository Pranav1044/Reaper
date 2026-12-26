# Reaper progress

This file records what has been confirmed, what is in progress, and decisions made after the PRD. If a later decision here differs from `docs/PRD.md`, follow this file.

Do not put API keys, Spotify secrets, passwords, or other credentials in this file.

## Status

| Step | Name | Status |
| --- | --- | --- |
| 1 | Setup and microphone test | Passed |
| 2 | Wake word | Passed |
| 3 | Speech to text | Passed |
| 4 | Voice replies | Passed |
| 5 | Intent routing | Passed |
| 6 | Song play | Passed |
| 7 | Playback controls | Built, waiting for laptop confirmation |
| 8 | Silent auto-start | Not started |

Current step: **Steps 1-6 passed**. **Step 7** is built and waiting for Pranav to confirm pause, resume, next, previous, the which-one follow-up, and song memory on the laptop. Do not start Step 8 until Pranav asks.

No current step builds the main app that listens continuously for `Reaper` with no keyboard input. Test scripts may still ask for Enter. Step 8 will build that continuous listener, with silent auto-start.

`music_service` is `ytmusic`. Spotify code stays off until Pranav says he has Premium.

Repository: https://github.com/Pranav1044/Reaper

Latest Step 5 branch: `cursor/reaper-step5-intent-routing-5e61`

Step 5 pull request: https://github.com/Pranav1044/Reaper/pull/6

Latest Step 6 branch: `cursor/reaper-step6-spotify-play-3e3f`

Step 6 pull request: https://github.com/Pranav1044/Reaper/pull/7

Ad-check fix branch: `cursor/reaper-ad-check-fix-3e3f`

Ad-check fix pull request: https://github.com/Pranav1044/Reaper/pull/8

Ad-capture branch: `cursor/reaper-ad-capture-3e3f`

Ad-capture pull request: https://github.com/Pranav1044/Reaper/pull/9

Ad-detect branch: `cursor/reaper-ad-detect-3e3f`

Ad-detect pull request: https://github.com/Pranav1044/Reaper/pull/11

Latest Step 7 branch: `cursor/reaper-step7-playback-controls-104d`

These Step 6 and Step 7 branches are not merged into `main`. Ask Pranav before merging.

## What is built

- Wake word, speech to text, voice replies, and intent routing from Steps 1-5.
- Play song opens a matching YouTube Music watch URL in the default browser.
- Auto-skip watches the YouTube Music page and presses YouTube's own Skip button.
- Pause, resume, next, and previous press the YouTube Music player buttons first, then the Windows media session, then a media key. Pause leaves a paused song paused. Resume leaves a playing song playing.
- After Reaper asks which song, it listens immediately. The answer does not need Enter or `Reaper`.
- Spotify Web API and desktop Spotify automation stay in the repo and stay unused while `music_service` is `ytmusic`.

## Voice

The main voice is Gemini TTS, model `gemini-3.8-flash-tts`, voice `Laomedeia`, style `cheerful, energetic and natural, speaking Hinglish`. Replies are short Hinglish, in Roman script by default.

Fallbacks, in order: edge-tts with `hi-IN-SwaraNeural`, then offline pyttsx3. Live lines fall back if Gemini takes over 5 seconds, fails, or hits the quota. Common replies are cached. The microphone stays off while Reaper is speaking.

Step 4 passed on the laptop: the replies sounded cheerful and natural, and Reaper did not wake itself.

## Song play and selection

- If play has no song name, the reply is `Kaunsa gaana, sir?`.
- The song query comes from the speech alternatives after removing `Reaper` and the command words. A request may name the artist.
- Search uses YouTube Music. The chosen watch URL is confirmed with YouTube oEmbed, then opened as `https://music.youtube.com/watch?v=...`.
- Remix, mix, live, and cover versions are scored down. An exact or solo artist match is preferred, so the official song beats a remix or a collaboration when the artist was named.
- If a song is not saved, Reaper asks which artist, even when one match looks likely. It offers up to 2 choices, or another artist name. Liked songs are unused for now.
- After a successful open, the song, artist, and video link are saved in `cache/song_memory.json`. That file stays out of git.
- The next request plays the saved song directly. Small speech mistakes such as `hop` for `hope` still match. Two close saved songs ask again.
- `Play <song> by <artist>` plays that artist and updates the saved choice.
- `Galat gaana` or `artist badlo` forgets the last played song, including spellings such as `hop` and `hope`, stops that song, and asks again without offering the rejected artist first. `Ye gaana bhool jao`, `forget song <name>`, and `<name> bhool jao` delete it. Reaper says what was removed, or `Sir, woh gaana saved nahi tha`.
- If a saved link no longer works, Reaper searches again.
- The 26 Dec 2026 YouTube Music experiment chose **5/5** songs:
  - Tum Hi Ho by Arijit Singh: `Tum Hi Ho` (Arijit Singh) `https://music.youtube.com/watch?v=fsiPzT50ZiM`
  - Kesariya by Arijit Singh: `Kesariya (From "Brahmastra")` (Arijit Singh) `https://music.youtube.com/watch?v=NJAv_7lHUIU`
  - Blinding Lights by The Weeknd: `Blinding Lights` (The Weeknd) `https://music.youtube.com/watch?v=J7p4bzqLvCw`
  - Shape of You by Ed Sheeran: `Shape of You` (Ed Sheeran) `https://music.youtube.com/watch?v=xTvyyoF_LZY`
  - Believer by Imagine Dragons: `Believer` (Imagine Dragons) `https://music.youtube.com/watch?v=Kx7B-XvmFtE`
- If the wake word is present and the command is not supported yet, such as `awaaz badha do`, the reply is `Sorry sir, yeh abhi nahi aata`.

## Auto-skip

`auto_skip_ads` is on by default. Watching starts as soon as the song URL opens. The watcher starts COM on its own thread and reads the YouTube Music page the same way capture mode does: the page document, not bookmarks, tabs, or the profile name.

An ad is playing when a text element starts with `Sponsored`, or the page says `Video will play after ad`, or a `My Ad Center` button is present. When an ad starts, Reaper says `Abhi ad chal raha hai` once per ad break.

Skip is a button, control type 50000, named exactly `Skip`. `Next` is never pressed. The watcher presses Skip with the UI Automation Invoke pattern, with focus stealing turned off, so it does not use the mouse or keyboard focus. It then checks that Skip disappeared. If Skip is still visible, it logs the error and retries. It does not block, mute, speed up, or seek through ads. An ad with no Skip button plays fully.

The media session title is not used to identify the song, because during an ad it shows the ad title. Watching continues between ad 1 and ad 2, including when the first ad has no Skip button. One failed check is retried quietly. The error is logged once. After 10 failed checks in a row, Reaper says `Sir, ad check nahi ho pa raha`. Watching stops when music stops or Pranav says `Reaper stop`.

The Windows error `(-2147220991, An event was unable to invoke any of the subscribers)` was reproduced on `CurrentName` and `CurrentIsEnabled` after a page element was gone. The watcher now finds the window and elements again on every check.

### What the live test verified

Pranav confirmed Step 6 passed after the laptop test.

On the laptop capture, Windows could see the ad. The first of two ads had no Skip button. Skip appeared on the second ad, about 20 seconds after the first began. `python spotify_test.py --check` replays that evidence sequence from `ad_replay_fixture.txt` and confirms an ad is detected and Skip is found. The laptop capture log itself is not in the repo.

On this Cloud Agent VM, the live watch opened Believer and logged `ad=no skip=no` every second. Ads seen: 0. Skips clicked: 0. Playback did not start here, so this VM did not press a real Skip button. An earlier VM check did confirm that a background UI Automation press can change the YouTube Music page without moving the mouse or taking keyboard focus.

## Config settings

Names only. Values and keys stay in the local `config.json`.

`wake_word`, `commands_file`, `stt_language_primary`, `stt_language_secondary`, `gemini_api_key`, `tts_model`, `tts_voice`, `tts_style`, `tts_script`, `tts_variations`, `tts_live_timeout_seconds`, `tts_cache_timeout_seconds`, `edge_tts_voice`, `tts_rate`, `tts_pitch`, `tts_fallback_rate`, `tts_cache_dir`, `replies`, `vosk_model_dirs`, `music_service`, `auto_skip_ads`, `spotify_use_web_api`, `spotify_client_id`, `spotify_client_secret`, `spotify_redirect_uri`, `spotify_market`, `spotify_cache`, `log_file`.

Keep `music_service` as `ytmusic` until Pranav says he has Premium. `spotify_use_web_api` stays false while YouTube Music is the play service. Reaper never asks for or stores a Spotify or Google password.

## How to run and test

Use Windows PowerShell in the Reaper folder.

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

`config.json` is local and gitignored. Copy `config.example.json` to `config.json` if needed. Paste keys only into `config.json`.

The current Step 7 code is on `cursor/reaper-step7-playback-controls-104d`.

```powershell
git fetch origin
git checkout cursor/reaper-step7-playback-controls-104d
git pull origin cursor/reaper-step7-playback-controls-104d
```

### Step 1

```powershell
python mic_test.py
```

Pass: a spoken sentence plays back clearly, at a normal listening level.

### Step 2

```powershell
python wake_test.py
```

The first run downloads the offline English and Hindi Vosk models. Say "Reaper", then talk normally without saying Reaper. Press Ctrl+C to stop.

Pass: "Reaper" is detected, and normal talk is ignored.

### Step 3

```powershell
python stt_test.py
```

Needs internet. Press Enter, then say one English or Hinglish command, including a song name. The test prints every `en-IN` and `hi-IN` alternative and does not translate the heard text.

Pass: English and Hinglish commands, with song names, come out usably. A misheard song name is acceptable if the intended name appears in one of the alternatives.

### Step 4

```powershell
python tts_test.py
```

The test speaks `Ji sir, abhi chalati hoon!`, `Ho gaya sir!`, and one live line with a song name.

Pass: the replies sound cheerful and natural, and Reaper is not detected from its own voice.

### Step 5

```powershell
python intent_test.py --check
python intent_test.py
```

`--check` runs the automated routing cases in `intent_cases.json`. The microphone test needs internet. Press Enter, then say one command that starts with Reaper.

Pass: English and Hinglish phrases reach the same action. `awaaz badha do` gets `Sorry sir, yeh abhi nahi aata`.

### Step 6

```powershell
python spotify_test.py --check
python spotify_test.py --experiment
python spotify_test.py --ads
python spotify_test.py
```

`--check` runs the automated matching cases, including `Kaunsa gaana, sir?`, ask-if-unsure, Skip matching, and the ad replay. It does not need Spotify keys, a Spotify login, or a Google login.

`--experiment` finds a YouTube Music song for the same 5 songs and opens each watch URL. It prints the chosen song, artist, and URL.

`--ads` plays one song and watches for a real YouTube Music ad. It logs each detection and Skip click.

`--ad-buttons` prints the browser window title and the button names Windows can see.

`--ad-capture` logs the media session title and the YouTube Music page elements once a second until Ctrl+C. The log stays in `logs/ad_capture.log` and is not committed.

`--controls` still sends pause, resume, next, and previous. The Step 7 test is `python controls_test.py`.

The microphone test needs internet. Press Enter, then say one play command that starts with Reaper. Say `Reaper stop` to stop watching.

Pass: the requested song opens on YouTube Music, and a skippable ad is skipped with YouTube's own Skip button.

### Step 7

```powershell
git fetch origin
git checkout cursor/reaper-step7-playback-controls-104d
git pull origin cursor/reaper-step7-playback-controls-104d
python controls_test.py --check
python controls_test.py --live
python controls_test.py
```

`--check` runs the automated routing, control, which-one answer, and song-memory cases. `--live` opens Believer, then pauses, pauses again, resumes, skips next, and goes previous. The microphone test needs internet. Play a song, then say one English or Hinglish control command that starts with Reaper. If Reaper asks a question, including `Kaunsa gaana, sir?` or which artist, answer immediately with the song name or the artist name, `first` / `pehla` / `pahla` / `pehle wala`, or `second` / `doosra` / `dusra` / `doosre wala`. Do not press Enter and do not say Reaper. `Cancel` or `rehne do` cancels. An unclear answer is asked once more. After 8 seconds of silence, Reaper stops waiting. Ask for the same unsaved song again: the first play asks, and the second play does not. `Reaper galat gaana` or `Reaper artist badlo` forgets that song, stops it, and asks again without offering the rejected artist first. `Reaper ye gaana bhool jao`, `Reaper forget song Hope`, or `Reaper Hope bhool jao` deletes the saved song.

Pass: pause, resume, next, and previous work by voice. A second pause leaves the song paused. A second resume leaves the song playing. The which-one answer works without Enter and without Reaper. The first play of an unsaved song asks, and the second play uses the saved choice.

Step 7 is built. It has not been confirmed on the laptop yet.

### Step 8

Not started. When Pranav asks, Step 8 builds silent auto-start and the main app loop. That app listens continuously for `Reaper` with no keyboard input, runs with no console after login, runs only once, and stops by voice.

## Known problems

- Speech recognition often mishears the wake word as repair, rip, ripa, report, repeat, kripa, or kripya, and the Hindi forms रिपेयर, रिप, रिपोर्ट, कृपा, and कृपया.
- Song names are often misheard. In Step 3, "Hope" was heard as "hop", and "Mudda" was ranked behind "Munda". The intended name did appear in the alternatives.
- Gemini TTS can hang or take longer than 5 seconds. Live replies then fall back to edge-tts. Cache generation uses a longer timeout and must not block forever.
- The PRD diagram image is referenced by `docs/PRD.md` and is not in this repository.
- YouTube Music autoplay depends on the browser. The play path opens the watch URL.
- On 26 Dec 2026 the Spotify desktop experiment played **0/5**. It resumed the previous song instead of the search result. That path stays unused.
- On this Cloud Agent VM, YouTube and YouTube Music often showed Google's unusual-traffic check, so playback, media keys, and a live Skip click could not be confirmed here.
- The laptop capture log is not in this repository. The replay test uses `ad_replay_fixture.txt`, written from the capture evidence Pranav reported.
- Step 7 still needs Pranav's laptop confirmation for pause, resume, next, previous, the which-one follow-up, and song memory.
- On this Cloud Agent VM, YouTube Music opened the Believer watch URL, but the song stayed paused on a loading page. Play, the media session, and the media key did not start playback here, so the live Step 7 check could not confirm pause, resume, next, or previous on this VM.
- Step 8, silent auto-start and continuous Reaper listening with no keyboard input, is not built.
- This Cloud Agent VM has no microphone, so the live which-one listen path could not be spoken here. The automated answer, retry, and 8-second silence checks did run.

## Not yet tested

- Step 7 on the laptop: pause, resume, next, and previous by voice, the which-one follow-up with no Enter and no Reaper, and song memory.
- Step 8 silent auto-start and continuous Reaper listening.
- Spotify play, which stays off until Pranav has Premium.
- Volume commands, app control, and chat mode.

## Decisions

### Working rules

- Build one confirmed step at a time. After each step, test, then stop and wait for Pranav to confirm.
- A failed test is fixed before the next step.
- Do only the step Pranav asks for.
- Ask before adding a library or changing Windows settings.
- Keep secrets in `config.json` only. Never commit `config.json`, logs, recordings, or cached tokens.
- Never ask for or store a Spotify or Google password.

### Step 1

- The first microphone playback was too quiet. Quiet recordings are raised toward a normal listening level before playback.

### Step 2

- Wake-word detection is offline with Vosk.
- Use both the small English model and the small Hindi model.
- English listens for `reaper`. Hindi listens for `रीपर`.

### Step 3

- Speech to text is online with SpeechRecognition.
- Call `recognize_google` with `show_all=True` for both `en-IN` and `hi-IN`.
- Print every alternative. Do not translate the recognized text.
- Keep every alternative for later steps. Do not keep only the first transcript.

### Step 4

- The PRD names pyttsx3 as the voice. pyttsx3 sounded robotic and unclear, so it is only the offline fallback.
- edge-tts was tried next and sounded flat. It remains the online fallback. The approved fallback voice is `hi-IN-SwaraNeural`. `just-playback` plays the audio files.
- The main voice is Gemini `gemini-3.8-flash-tts`, using the `google-genai` library.
- The chosen voice is `Laomedeia`. Other voices do not need to be compared again.
- The style is `cheerful, energetic and natural, speaking Hinglish`.
- Roman script is the default reply script. Devanagari versions stay in the config.
- Common replies are pre-generated as 4 cached variations.
- New text is generated live. If that takes over 5 seconds, fails, or hits the quota, fall back to edge-tts, then pyttsx3.
- The microphone stays off while Reaper is speaking.

### Step 5

- Command phrases live in the editable file `commands.json`.
- English and Hinglish phrases must reach the same action.
- Check next, previous, pause, and resume before play, even when the sentence also contains `gana chala do`.
- Fillers are noise, not song names.
- If play has no song name, the reply is `Kaunsa gaana, sir?`.
- Require the wake word. Ignore anything without it.
- If the wake word is present and the command is not supported yet, such as `awaaz badha do`, the reply is `Sorry sir, yeh abhi nahi aata`.
- Use every speech alternative.
- Automated cases live in `intent_cases.json`.

### Step 6

- Play uses YouTube Music while `music_service` is `ytmusic`.
- `"music_service": "spotify"` is the later switch. Do not switch until Pranav says he has Premium.
- The Spotify Web API client stays in `skills/spotify_api.py`. The desktop UI automation module stays in `skills/spotify_desktop.py`. Both stay unused for now.
- No new library was added for YouTube Music search or ad skip. `comtypes` and `pywin32` were already in the project.
- Automated matching cases live in `spotify_cases.json`.
- Liked songs are unused for now.

### Step 7

- Pause, resume, next, and previous stay on YouTube Music while `music_service` is `ytmusic`.
- YouTube Music player buttons are tried first: Play, Pause, Next, and Previous. The Windows media session is next. A Windows media key is the fallback.
- Pause does not toggle. If the song is already paused, it stays paused. If the song is already playing, resume leaves it playing.
- The media-key sender now uses the full 64-bit Windows INPUT size, so Windows accepts the key.
- Whenever a reply asks a question, Reaper waits for the answer. The shared waiter is `core/ask.py`. A skill gives the question, the accepted answers, and what to do with each. Listening starts after Reaper finishes speaking, with no Enter in the main app and no `Reaper`.
- This waiter is used for `Kaunsa gaana, sir?`, which artist, `Did you mean...?`, and later confirmations such as shutdown or delete. Yes and no accept `haan`, `ji`, `kar do`, `nahi`, `mat karo`, and `rehne do`. `Cancel` or `rehne do` always ends the question.
- An unclear answer is asked once more, and is never treated as yes or as a new command. After 8 seconds of silence, Reaper says `Theek hai sir` and does nothing.
- The answer is matched against the offered choices first. `first` may be heard as `pehla`, `pahla`, `pehle`, `pahle`, `पहला`, `पहले`, `pehli`, or `1`. `second` may be heard as `dusra`, `doosra`, `doosre`, `दूसरा`, `दूसरे`, or `2`. `first` plays the first offered result and its stored video ID. A new artist is searched only when the answer matches no number and no offered artist, and that result is confirmed before play or save. An answer word is never saved as a song alias. `Cancel` or `rehne do` cancels.
- The which-one answer uses the same shared waiter.
- Test scripts may still use Enter. The main app must not.
- Unsaved songs ask which artist. A successful open saves the song, artist, and link. The next play uses that saved choice.
- No new library was added.

### Step 8

- Step 8 builds silent auto-start and the main app that listens continuously for `Reaper` with no keyboard input.

## Later ideas

These are not the next step unless Pranav asks for them.

- Volume and other system controls, including `awaaz badha do`.
- Open and close apps and websites.
- Chat mode for open questions.
- Time and date, files and folders, typing, and window control.
- Silent auto-start is Step 8, not a later idea, and it is not started. Continuous listening for `Reaper` with no keyboard input is also Step 8.

Shutdown, delete, and send actions always ask for a spoken confirmation.

If there is no internet, the wake word should still work, and Reaper should say that commands need internet.
