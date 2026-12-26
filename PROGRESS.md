# Reaper progress

If this file differs from `docs/PRD.md`, follow this file. No keys or passwords here.

## Current state

Steps 1-6 passed. Step 7 is built on `cursor/reaper-step7-playback-controls-104d` and waits for laptop confirmation. Step 8 is not started. Do not start the next step until Pranav asks. Do not merge until Pranav asks.

`music_service` is `ytmusic`. Spotify stays off until Pranav has Premium. Test scripts may use Enter. The main app, built in Step 8, listens for `Reaper` with no keyboard input.

Step 7 laptop test: `python controls_test.py --check`, then `python controls_test.py`. `--check` prints only failures and one summary line. Add `--verbose` for each case.

## Decisions

- Build one confirmed step at a time. Ask before a new library or a Windows setting change.
- Voice: Gemini `gemini-3.8-flash-tts`, `Laomedeia`, cheerful Hinglish. Fallbacks: edge-tts `hi-IN-SwaraNeural`, then pyttsx3. Live TTS falls back after 5 seconds. Mic stays off while speaking.
- Wake word is offline Vosk. Speech to text keeps every `en-IN` and `hi-IN` alternative.
- Commands live in `commands.json`. Next, previous, pause, and resume beat play. No wake word means ignore. Unknown command: `Sorry sir, yeh abhi nahi aata`.
- Play opens a YouTube Music watch URL. Unsaved songs ask which artist. A successful open saves song, artist, and link in `cache/song_memory.json`.
- Forget commands run before play. `galat gaana` stops the song and asks again without the rejected artist.
- Pause, resume, next, and previous use the YouTube Music buttons, then the media session, then a media key. Pause and resume do not toggle.
- Every question uses `core/ask.py`. Listen right after speaking. Yes: `haan`, `ji`, `kar do`. No: `nahi`, `mat karo`. `Cancel` or `rehne do` ends the question. Silence for 8 seconds says `Theek hai sir`.
- `first` / `pahla` plays the first offered result by its stored video ID. Answer words are never saved as aliases.
- Auto-skip presses only a button named exactly `Skip`. It does not block or seek ads.
- Step 8 builds silent auto-start and continuous `Reaper` listening.

## Known bugs

- The wake word is often heard as repair, rip, report, repeat, kripa, or the Hindi forms.
- Song names are often misheard. `Hope` was heard as `hop`. The intended name should appear in the alternatives.
- Gemini TTS can exceed 5 seconds and fall back to edge-tts.
- This Cloud Agent VM often hits Google's unusual-traffic check, has no microphone, and did not start YouTube Music playback.
- Step 7 still needs laptop confirmation for controls, the question waiter, and song memory.
- The PRD diagram image is missing from the repo.
