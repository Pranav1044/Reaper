# Reaper progress

If this file differs from `docs/PRD.md`, follow this file. No keys or passwords here.

## Current state

Steps 1-7 passed. Next is Step 8. Do not start Step 8 until Pranav asks. Do not merge until Pranav asks.

Current branch: `cursor/reaper-token-usage-104d`

## Decisions

- `music_service` is `ytmusic`. Spotify stays off until Pranav has Premium. Never ask for or store a Spotify or Google password.
- Voice: Gemini `gemini-3.8-flash-tts`, `Laomedeia`, cheerful Hinglish. Fallbacks: edge-tts `hi-IN-SwaraNeural`, then pyttsx3. Live TTS falls back after 5 seconds.
- Auto-skip presses only a button named exactly `Skip`.
- Song memory: an unsaved song asks which artist. A successful open saves song, artist, and link in `cache/song_memory.json`. The next play uses that choice. Forget commands run before play.
- Follow-up questions use `core/ask.py`. After Reaper asks, listen at once with no Enter and no `Reaper`. Yes: `haan`, `ji`, `kar do`. No: `nahi`, `mat karo`. `Cancel` or `rehne do` ends the question. Silence for 8 seconds says `Theek hai sir`.
- Pause, resume, next, and previous use the YouTube Music buttons, then the media session, then a media key. Pause and resume do not toggle.
- Test scripts may use Enter. The main app, built in Step 8, listens for `Reaper` with no keyboard input.
- Step 8 builds silent auto-start and continuous `Reaper` listening.

## How to run and test

```powershell
.\.venv\Scripts\Activate.ps1
python controls_test.py --check
python controls_test.py
```

`config.json` is local. Copy `config.example.json` if needed. `--check` prints only failures and one summary line. `--verbose` prints each case.

Play a song, then say a control command that starts with Reaper. If Reaper asks a question, answer immediately. `python spotify_test.py --check` and `python intent_test.py --check` still cover play and routing.

## Open bugs

- The wake word is often heard as repair, rip, report, repeat, kripa, or the Hindi forms.
- Song names are often misheard. The intended name should appear in the alternatives.
- Gemini TTS can exceed 5 seconds and fall back to edge-tts.
- The PRD diagram image is missing from the repo.

## Untested

- Step 8 silent auto-start and continuous `Reaper` listening: untested.
- Spotify play: untested, and off until Premium.
- Volume, app control, and chat: untested.
- This Cloud Agent VM has no microphone and often cannot start YouTube Music playback. Laptop results are the confirmation.
