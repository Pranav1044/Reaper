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
| 6 | Song play | In progress, YouTube Music watch URL |
| 7 | Playback controls | In progress, media keys only |
| 8 | Silent auto-start | Not started |

Current step: **6 in progress**. Play song opens a matching YouTube Music watch URL in the default browser. `music_service` is `ytmusic`. `auto_skip_ads` is on. Spotify stays off until Pranav asks to switch. Wait for Pranav to confirm the YouTube Music play and ad-skip test before treating Step 6 as passed.

Repository: https://github.com/Pranav1044/Reaper

Latest Step 5 branch: `cursor/reaper-step5-intent-routing-5e61`

Step 5 pull request: https://github.com/Pranav1044/Reaper/pull/6

Latest Step 6 branch: `cursor/reaper-step6-spotify-play-3e3f`

Ad-check fix branch: `cursor/reaper-ad-check-fix-3e3f`

Ad-capture branch: `cursor/reaper-ad-capture-3e3f`

Ad-detect branch: `cursor/reaper-ad-detect-3e3f`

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
git checkout cursor/reaper-ad-detect-3e3f
git pull origin cursor/reaper-ad-detect-3e3f
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python spotify_test.py --check
python spotify_test.py
```

`--check` runs the automated matching cases, including `Kaunsa gaana, sir?`, ask-if-unsure, and Skip-button matching. It does not need Spotify keys, a Spotify login, or a Google login. `python spotify_test.py --experiment` finds a YouTube Music song for the same 5 songs and opens each `music.youtube.com/watch` URL in the default browser. The test prints the chosen song, artist, and URL. `python spotify_test.py --controls` opens one song and sends pause, resume, next, and previous. `python spotify_test.py --ads` plays one song and watches for a real YouTube Music ad. `python spotify_test.py --ad-buttons` prints the browser window title and the button names Windows can see. `python spotify_test.py --ad-capture` logs the media session title and the YouTube Music page elements once a second until Ctrl+C. The log stays in `logs/ad_capture.log` and is not committed. The microphone test needs internet. Press Enter, then say one play command that starts with Reaper. Say `Reaper stop` to stop watching.

Pass: the requested song opens on YouTube Music in the default browser, on the matching watch URL. Pause, resume, next, and previous work with that playback. When an ad starts, Reaper says `Abhi ad chal raha hai` once, then presses YouTube's Skip button when it appears, without moving the mouse or taking keyboard focus.

## Known problems

- Speech recognition often mishears the wake word as repair, rip, ripa, report, repeat, kripa, or kripya, and the Hindi forms रिपेयर, रिप, रिपोर्ट, कृपा, and कृपया.
- Song names are often misheard. In Step 3, “Hope” was heard as “hop”, and “Mudda” was ranked behind “Munda”. The intended name did appear in the alternatives.
- Gemini TTS can hang or take longer than 2 seconds. Live replies then fall back to edge-tts. Cache generation uses a longer timeout and must not block forever.
- The PRD diagram image is referenced by `docs/PRD.md` and is not in this repository.
- Spotify Premium is still an open question. The Web API play plan needs Premium.
- On 26 Dec 2026 the 5-song Spotify desktop experiment played **0/5**. It resumed the previous song instead of the search result.
- YouTube autoplay in the default browser depends on that browser's autoplay setting. The test opens the watch URL.
- On 26 Dec 2026 this Cloud Agent VM could choose YouTube Music songs, but Edge opened Google's unusual-traffic check instead of the watch page. Playback and media keys could not be confirmed on that VM. The laptop test still needs to confirm play and the media keys.
- On 26 Dec 2026 the ad-skip test on this Cloud Agent VM opened the Believer watch URL, but the YouTube Music player stayed idle at 0:00. No real ad appeared, so Skip could not be tested on a live ad here. The laptop test still needs a real ad.
- On 26 Dec 2026 Chrome on this VM opened the Believer watch URL and Google showed an unusual-traffic check. Windows UI Automation could see that Chrome page, including `I'm not a robot`. No ad played, so the Skip button was not visible and was not clicked. The ad watcher ran for 12 seconds with 0 failed checks. Chrome was left signed out, and it was not set as the default browser.
- On 26 Dec 2026 the capture test on this VM wrote `logs/ad_capture.log` with the Chrome page elements and left out bookmarks, tabs, and the profile name. No ad appeared, so ad detection was not changed from a live ad log. The laptop capture still needs a real ad.
- The laptop capture log was not on this VM. Ad detection was updated from the capture evidence: Sponsored text, `Video will play after ad`, `My Ad Center`, and a Skip button on the second ad about 20 seconds after the first began. `python spotify_test.py --check` replayed that sequence and found the ad and Skip. The live watch on this VM logged `ad=no skip=no` every second and saw 0 ads, because playback did not start.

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

- Pranav does not have Spotify Premium, so play uses YouTube Music for now.
- `config.json` has `"music_service": "ytmusic"`. Later, `"music_service": "spotify"` is the only switch needed to use Spotify. Do not switch until Pranav asks.
- The Spotify Web API client stays in `skills/spotify_api.py`. The desktop UI automation module stays in `skills/spotify_desktop.py`. Both stay unused while `music_service` is `ytmusic`.
- Play song finds the matching YouTube Music song and opens `https://music.youtube.com/watch?v=...` in the default browser. No new library was added. Search uses YouTube Music's public web search, and the watch URL is confirmed with YouTube oEmbed.
- After play, Reaper watches the YouTube Music window about once a second while music is playing, including later songs. When an ad starts, it says `Abhi ad chal raha hai` once per ad break. As soon as YouTube's own Skip button appears, it presses that button and clicks nothing else. It does not block, mute, speed up, or seek through ads. Unskippable ads play fully.
- The Skip press uses Windows UI Automation with focus stealing turned off, so it does not move the mouse. `comtypes` and `pywin32` were already in the project. No new library was added.
- The ad watcher reads the YouTube Music page the same way capture mode does. An ad is playing when a text element starts with `Sponsored`, or the page says `Video will play after ad`, or a `My Ad Center` button is present. Skip is a button named exactly `Skip`. The watcher presses it with Invoke, then checks that it disappeared. If it is still there, the watcher logs the error and retries. The media session title is not used, because during an ad it shows the ad title. Watching continues between two ads, including when the first ad has no Skip button. One failed check is retried quietly. The error is logged once, not every second. After 10 failed checks in a row, Reaper says `Sir, ad check nahi ho pa raha`.
- The error `(-2147220991, An event was unable to invoke any of the subscribers)` was reproduced on `CurrentName` and `CurrentIsEnabled`. Windows prints that COM text for this code. UI Automation uses the same code when the element is gone, which happens when the page rebuilds.
- `"auto_skip_ads": true` in `config.json` turns this on. Set it to `false` to leave ads alone.
- Watching stops when music stops or when Pranav says `Reaper stop`.
- If play has no song name, the reply is `Kaunsa gaana, sir?`.
- If the match is unsure, Reaper asks which song or did you mean. Liked songs are unused for now.
- Pause, resume, next, and previous use Windows media keys.
- Reaper never asks for or stores a Spotify or Google password.
- Remove `Reaper` and the command words, then use the song query from the speech alternatives.
- A song request may name the artist.
- Automated matching cases live in `spotify_cases.json`.
- The 26 Dec 2026 YouTube Music experiment chose **5/5** songs:
  - Tum Hi Ho by Arijit Singh: `Tum Hi Ho` (Arijit Singh) `https://music.youtube.com/watch?v=fsiPzT50ZiM`
  - Kesariya by Arijit Singh: `Kesariya (From "Brahmastra")` (Arijit Singh) `https://music.youtube.com/watch?v=NJAv_7lHUIU`
  - Blinding Lights by The Weeknd: `Blinding Lights` (The Weeknd) `https://music.youtube.com/watch?v=J7p4bzqLvCw`
  - Shape of You by Ed Sheeran: `Shape of You` (Ed Sheeran) `https://music.youtube.com/watch?v=xTvyyoF_LZY`
  - Believer by Imagine Dragons: `Believer` (Imagine Dragons) `https://music.youtube.com/watch?v=Kx7B-XvmFtE`
- On that same VM, Edge opened the watch URLs and Google showed an unusual-traffic check, so the songs did not start and the media key test could not confirm pause, resume, next, or previous.
- The 26 Dec 2026 ad-skip check on this VM confirmed Skip-button matching, and a background UI Automation press changed the YouTube Music page without moving the mouse or taking keyboard focus. The live ad test saw **0** ads because the player never started.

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
