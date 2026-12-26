# Reaper progress

This file records what has been confirmed, what is in progress, and decisions made after the PRD. If a later decision here differs from `docs/PRD.md`, follow this file.

Do not put API keys, Spotify secrets, or other credentials in this file.

## Status

| Step | Name | Status |
| --- | --- | --- |
| 1 | Setup and microphone test | Passed |
| 2 | Wake word | Passed |
| 3 | Speech to text | Passed |
| 4 | Voice replies | Passed |
| 5 | Intent routing | Passed |
| 6 | Spotify search and play | In progress |
| 7 | Playback controls | In progress, media keys only |
| 8 | Silent auto-start | Not started |

Current step: **6 in progress**. Pranav does not have Spotify Premium, so the Web API is off. Wait for Pranav to confirm the desktop play test before treating Step 6 as passed.

Repository: https://github.com/Pranav1044/Reaper

Latest Step 5 branch: `cursor/reaper-step5-intent-routing-5e61`

Step 5 pull request: https://github.com/Pranav1044/Reaper/pull/6

Latest Step 6 branch: `cursor/reaper-step6-spotify-play-3e3f`

## How to run and test

Use Windows PowerShell in the Reaper folder.

```powershell
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

`config.json` is local and gitignored. Copy `config.example.json` to `config.json` if needed. Paste keys only into `config.json`.

### Step 1

```powershell
python mic_test.py
```

Pass: a spoken sentence plays back clearly, at a normal listening level.

### Step 2

```powershell
python wake_test.py
```

The first run downloads the offline English and Hindi Vosk models. Say “Reaper”, then talk normally without saying Reaper. Press Ctrl+C to stop.

Pass: “Reaper” is detected, and normal talk is ignored.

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

Paste the Gemini API key into `config.json` on the `gemini_api_key` line, or paste it when the test asks. The test speaks `Ji sir, abhi chalati hoon!`, `Ho gaya sir!`, and one live line with a song name.

Pass: the replies sound cheerful and natural, and Reaper is not detected from its own voice.

### Step 5

```powershell
git fetch origin
git checkout cursor/reaper-step5-intent-routing-5e61
git pull origin cursor/reaper-step5-intent-routing-5e61
python intent_test.py --check
python intent_test.py
```

`--check` runs the automated routing cases in `intent_cases.json`. The microphone test needs internet. Press Enter, then say one command that starts with Reaper. This step routes the command. It does not play Spotify.

Pass: English and Hinglish phrases reach the same action.

### Step 6

```powershell
git fetch origin
git checkout cursor/reaper-step6-spotify-play-3e3f
git pull origin cursor/reaper-step6-spotify-play-3e3f
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python spotify_test.py --check
python spotify_test.py
```

`--check` runs the automated matching and window-title cases. It does not need Spotify keys. `python spotify_test.py --experiment` opens Spotify search for 5 songs and counts a song as played only when the window title confirms it. The microphone test needs the Spotify desktop app signed in. Premium is not required. Press Enter, then say one play command that starts with Reaper.

Pass: the requested song plays in the desktop app, and Reaper says it started only after the window title confirms it.

## Known problems

- Speech recognition often mishears the wake word as repair, rip, ripa, report, repeat, kripa, or kripya, and the Hindi forms रिपेयर, रिप, रिपोर्ट, कृपा, and कृपया.
- Song names are often misheard. In Step 3, “Hope” was heard as “hop”, and “Mudda” was ranked behind “Munda”. The intended name did appear in the alternatives.
- Gemini TTS can hang or take longer than 2 seconds. Live replies then fall back to edge-tts. Cache generation uses a longer timeout and must not block forever.
- The PRD diagram image is referenced by `docs/PRD.md` and is not in this repository.
- Spotify Premium is still an open question. The Web API play plan needs Premium.
- On 26 Dec 2026 the 5-song desktop experiment on this Cloud Agent VM played **0/5** songs. Spotify was not signed in, the window title stayed `Spotify`, and Reaper did not claim playback. The laptop test still needs a signed-in Spotify desktop app.

## Decisions

### Working rules

- Build one confirmed step at a time. After each step, test, then stop and wait for Pranav to confirm.
- A failed test is fixed before the next step.
- Do only the step Pranav asks for.
- Ask before adding a library or changing Windows settings.
- Check current library and Spotify API rules before writing code.
- Keep secrets in `config.json` only. Never commit `config.json`.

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
- edge-tts was tried next and sounded flat. It remains the online fallback. The approved fallback voice is `hi-IN-SwaraNeural`. A small playback library, `just-playback`, was approved for playing the audio files.
- The main voice is Gemini `gemini-3.8-flash-tts`, using the `google-genai` library. This library was approved.
- The chosen voice is `Laomedeia`. It is stored in `config.json` as `tts_voice` so it can be changed later. Other voices do not need to be compared again.
- The style is `cheerful, energetic and natural, speaking Hinglish`.
- Replies are short, friendly Hinglish, not chatbot speech. Examples: `Ji sir, abhi chalati hoon!`, `Ho gaya sir!`, `Sorry sir, yeh gaana nahi mila`.
- Roman script is the default reply script. Devanagari versions stay in the config.
- Common replies are pre-generated as 4 cached variations so they can play instantly. Extra variations may be saved after the first playback.
- New text, such as a song name, is generated live. If that takes over 2 seconds, fails, or hits the quota, fall back to edge-tts, then pyttsx3.
- Cached audio made with another voice or style is deleted or regenerated.
- The microphone stays off while Reaper is speaking, so Reaper does not wake itself.
- The Gemini API key lives in `config.json` as `gemini_api_key`. Get a key from https://aistudio.google.com/apikey.

### Step 5

- Command phrases live in the editable file `commands.json`.
- English and Hinglish phrases must reach the same action.
- Check next, previous, pause, and resume before play, even when the sentence also contains `gana chala do`.
- `agla`, `next`, `naya`, `dusra`, or `koi aur`, together with a song word, means next.
- `pichla` or `pichhla`, `previous`, `pehle wala`, `purane wala`, or `purana wala`, together with a song word, means previous.
- `play song <name>` still plays when the song name contains a word such as `agla` or `naya`.
- Fillers are noise, not song names: `aisa karo`, `zara`, `please`, `yaar`, `mera`, `koi`, `wala`, `do`, `na`, and the extra forms kept in `commands.json`.
- If play has no song name, the reply is `Kaunsa gaana, sir?`.
- Require the wake word. Ignore anything without it.
- Accept wake-word mishearings only when a command follows: repair, rip, ripa, report, repeat, kripa, kripya, and the Hindi forms in `commands.json`.
- If the wake word is present and the command is not supported yet, such as `awaaz badha do`, the reply is `Sorry sir, yeh abhi nahi aata`.
- Use every speech alternative. If one alternative contains the wake word and a command, that can count even when the first alternative dropped the wake word.
- Automated cases live in `intent_cases.json`, including the sentences and alternatives from the failed Step 5 laptop test.
- Step 5 does not search or play Spotify.

### Step 6

- Pranav does not have Spotify Premium, so the Web API is off for now.
- The Web API client stays in `skills/spotify_api.py`. Turn it on later with `"spotify_use_web_api": true` in `config.json`.
- Play song opens the Spotify desktop app search with `spotify:search:...`, then tries to start the first song result with UI automation. No new library was added. This uses `comtypes` and `pywin32`, which were already in the project.
- Reaper never says a song is playing unless the Spotify window title confirms it.
- If playback cannot be confirmed, the reply is `Sir, search khol diya hai, aap play daba do`.
- Pause, resume, next, and previous use Windows media keys.
- Remove `Reaper` and the command words, then use the song query from the speech alternatives. The longest play query is used for desktop search.
- A song request may name the artist.
- Automated matching cases live in `spotify_cases.json`.
- The 26 Dec 2026 Cloud Agent experiment played 0/5 songs because Spotify was not signed in on that VM.

### Future ideas

These are not Phase 1 work unless Pranav asks for them.

Later phases from the PRD, in the proposed order:

1. Open and close apps and websites, including YouTube.
2. Time and date.
3. Volume, brightness, lock, sleep, and shutdown.
4. Files and folders.
5. Typing and window control.
6. AI chat for open questions.

Shutdown, delete, and send actions always ask for a spoken confirmation.

Other notes for later:

- Volume is not a Step 5 command. `awaaz badha do` should get the unsupported reply until that later phase.
- If there is no internet, the wake word should still work, and Reaper should say that commands need internet.
- Background noise or music should be tested so it neither triggers nor blocks Reaper.
- Without Spotify Premium, the Web API play plan does not work. The fallback mentioned in the PRD is opening the song in the app, where autoplay is not guaranteed.
