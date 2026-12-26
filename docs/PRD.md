# Reaper voice assistant PRD

26 Dec 2026 · @Master

## Overview and goals

Reaper is a Jarvis/Alexa-style Python assistant for a Windows laptop, built one confirmed step at a time. Phase 1 delivers the core and hands-free Spotify control.

- Long-term goal: full voice control of the laptop.
- Understands English, Hindi and Hinglish, including mixed sentences.
- Runs silently in the background and starts at Windows login.
- New features plug in as skills without changing the core.

Not in Phase 1: app control, system settings, files, typing and AI chat.

## Phase 1 features and commands

Every command starts with “Reaper”, said in the same sentence or followed by a pause.

| Action | English example | Hinglish example | Reaper does |
| --- | --- | --- | --- |
| Play a song | play song Liggi | Liggi gaana chalao | Says “Ok sir”, searches, plays in the desktop app |
| Pause | pause the song | gaana roko | Pauses playback |
| Resume | resume | gaana wapas chalao | Resumes playback |
| Next | next song | agla gaana | Skips forward |
| Previous | previous song | pichla gaana | Goes back |
| Stop Reaper | Reaper stop | Reaper band ho jao | Closes the assistant |

- Commands match by intent, not one fixed sentence.
- Command phrases live in an editable file.
- A song request may name the artist.
- If a song is not found or something fails, Reaper says so and logs it.

## Architecture and tech stack

A small core handles listening, routing, speaking and logging, and each feature is a separate skill.

![Diagram: Only commands after the wake word reach online recognition (command flow · wake word to reply)](images/chart-717168c432e98b40.png)

+ Wake word (highlighted) · offline, on the laptop
+ Speech to text · online, English and Hinglish
+ Intent router · picks the skill
+ Skill module · Spotify first, more later
+ Voice reply · text to speech
+ Log file · results and errors
+ Wake word → Speech to text
+ Speech to text → Intent router
+ Intent router → Skill module
+ Skill module → Voice reply
+ Voice reply → Log file

| Part | Choice |
| --- | --- |
| Language | Python |
| Wake word | Vosk (offline) |
| Speech to text | speech\_recognition, `en-IN` first, compared with `hi-IN` |
| Voice reply | pyttsx3 |
| Song search and control | spotipy (Spotify Web API) |
| Auto-start | pythonw.exe with Task Scheduler, “At log on” |
| Settings and keys | Separate config file, never shared or committed |

Spotify’s developer mode [requires the app owner to have Premium](https://developer.spotify.com/documentation/web-api/tutorials/february-2026-migration-guide). With Premium, Reaper uses the API to play and control songs. Without it, this API plan does not work, and the fallback is opening the song in the app, where autoplay is not guaranteed.

## Build steps and acceptance checks

After each step, the test is run and work stops until Pranav confirms it passed.

| Step | Build | Passes when |
| --- | --- | --- |
| 1 | Setup and microphone test | A spoken sentence is recorded and played back clearly |
| 2 | Wake word | “Reaper” is detected, normal talk is ignored |
| 3 | Speech to text | English and Hinglish test commands, with song names, come out usably |
| 4 | Voice replies | “Ok sir” is heard and does not re-trigger Reaper |
| 5 | Intent routing | English and Hinglish phrases reach the same action |
| 6 | Spotify search and play | The requested song plays in the desktop app |
| 7 | Playback controls | Pause, resume, next and previous work by voice |
| 8 | Silent auto-start | After restart it runs with no console, only once, and stops by voice |

Rules while building:

- A failed test is fixed before the next step.
- Changes to the plan, new libraries or Windows settings are approved first.
- Current library and Spotify API rules are checked before writing code.

## Later phases, risks and open questions

Later phases, in proposed order:

1. Open and close apps and websites, including YouTube.
2. Time and date.
3. Volume, brightness, lock, sleep and shutdown.
4. Files and folders.
5. Typing and window control.
6. AI chat for open questions.

Shutdown, delete and send actions always ask for a spoken confirmation.

| Risk | How it is handled |
| --- | --- |
| Hinglish song names are misheard | Test early in step 3 and compare both language settings |
| Background noise or music triggers or blocks Reaper | Tune the wake word and test while a song plays |
| Errors are invisible without a console | Spoken error message and log file |
| No internet | Wake word still works, Reaper says commands need internet |

Open questions:

- [ ] Do you have Spotify Premium?
- [ ] Are there other changes you want from the original Grok prompt?
