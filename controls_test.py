"""Step 7 playback-control test: pause, resume, next, and previous by voice."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any

from core.answer_listen import collect_answer_pcm, resolve_choice
from core.config import ensure_local_config
from core.intent import load_commands, log_route, play_song_queries, route_alternatives, route_text
from core.media_session import current_session, session_label
from core.song_match import SongDecision, Track, choose_song, interpret_answer
from core.song_memory import empty_memory, forget_song, forgotten_reply, load_memory, remember_song, save_memory
from skills.ytmusic_controls import player_buttons, player_status, press_player
from core.playback import apply_control, planned_control
from core.speech_to_text import transcribe_wav
from mic_test import amplify_pcm, list_devices, record_seconds, save_wav
from skills.ad_watch import stop_watching
from skills.spotify import SpotifyClient, SpotifyError, music_service
from skills.ytmusic import YouTubeMusicError

OUTPUT_PATH = Path(__file__).resolve().parent / "recordings" / "controls_test.wav"
DEFAULT_SECONDS = 6
CONTROL_INTENTS = ("pause", "resume", "next", "previous")
PAIR_CHECKS = (
    ("pause", "Reaper pause the song", "Reaper gaana roko"),
    ("resume", "Reaper resume", "Reaper gaana wapas chalao"),
    ("next", "Reaper next song", "Reaper agla gaana"),
    ("previous", "Reaper previous song", "Reaper pichla gaana"),
)
TEST_PHRASES = (
    "Reaper play song Believer",
    "Reaper pause the song",
    "Reaper gaana roko",
    "Reaper resume",
    "Reaper gaana wapas chalao",
    "Reaper next song",
    "Reaper agla gaana",
    "Reaper previous song",
    "Reaper pichla gaana",
)
REPLY_KEYS = {
    "pause": "paused",
    "resume": "resumed",
    "next": "next",
    "previous": "previous",
}


class FakePlayer:
    def __init__(self, title: str = "Believer", status: str = "Playing") -> None:
        self.session = {
            "title": title,
            "artist": "Imagine Dragons",
            "status": status,
            "app": "chrome",
        }
        self.session_calls: list[str] = []
        self.key_calls: list[str] = []
        self.session_works = True
        self.next_title = "Radio Song"

    def read(self) -> dict[str, str]:
        return dict(self.session)

    def send_session(self, action: str) -> bool:
        self.session_calls.append(action)
        if not self.session_works:
            return False
        self._apply(action)
        return True

    def send_key(self, action: str) -> None:
        self.key_calls.append(action)
        self._apply(action)

    def _apply(self, action: str) -> None:
        if action == "pause":
            self.session["status"] = "Paused"
            return
        if action == "resume":
            self.session["status"] = "Playing"
            return
        if action == "next":
            self.session["title"] = self.next_title
            self.session["status"] = "Playing"
            return
        if action == "previous":
            self.session["title"] = "Believer"
            self.session["status"] = "Playing"


def speak_or_print(text: str) -> None:
    if not text:
        return
    print(f"Reply: {text}")
    try:
        from core.voice import VoiceReply

        VoiceReply().speak(text)
    except Exception as error:
        print(f"Voice reply skipped ({error}).")


def control_reply(commands: dict[str, Any], action: str, ok: bool) -> str:
    replies = commands.get("replies") or {}
    if not ok:
        return str(replies.get("control_failed") or "Sorry sir, yeh control nahi chal paya")
    key = REPLY_KEYS.get(action) or ""
    return str(replies.get(key) or "Ho gaya sir!")


def best_query(queries: list[str]) -> str:
    cleaned = [query.strip() for query in queries if query.strip()]
    if not cleaned:
        return ""
    return max(cleaned, key=len)


def playback_snapshot() -> dict[str, str]:
    session = current_session()
    if not str(session.get("status") or "").strip():
        session["status"] = player_status()
    return session


def wait_for_session(timeout: float = 20.0) -> dict[str, str]:
    deadline = time.time() + timeout
    last = playback_snapshot()
    while time.time() < deadline:
        last = playback_snapshot()
        if last.get("status") or last.get("title"):
            if str(last.get("status") or "").lower() in {"playing", "paused"}:
                return last
            if player_buttons().get("pause") or player_buttons().get("play"):
                return last
        time.sleep(1)
    return last


def ensure_playing() -> dict[str, str]:
    snapshot = wait_for_session()
    if player_status() == "playing" or str(snapshot.get("status") or "").lower() == "playing":
        return playback_snapshot()
    if player_buttons().get("play"):
        print("YouTube Music is open, but the song is not playing. Pressing Play.")
        press_player("resume")
        time.sleep(2)
    return wait_for_session()


def run_checks() -> int:
    commands = load_commands()
    settings = ensure_local_config()
    failed = 0

    print("Checking the Windows media-key INPUT size...")
    if sys.platform == "win32":
        import ctypes
        from core.media_keys import INPUT

        size = ctypes.sizeof(INPUT)
        expected = 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28
        if size != expected:
            failed += 1
            print(f"  FAIL: INPUT size is {size}, expected {expected}")
        else:
            print(f"  PASS: INPUT size is {size}")
    else:
        print("  SKIP: media keys are Windows-only")

    print("Checking music_service stays on YouTube Music...")
    if music_service(settings) != "ytmusic":
        failed += 1
        print(f"  FAIL: music_service is {music_service(settings)!r}")
    else:
        print("  PASS: music_service is ytmusic")

    print("Checking English and Hinglish playback commands...")
    for intent, english, hinglish in PAIR_CHECKS:
        english_route = route_text(english, commands)
        hinglish_route = route_text(hinglish, commands)
        same = (
            english_route.intent == intent
            and hinglish_route.intent == intent
            and english_route.action == hinglish_route.action
        )
        status = "PASS" if same else "FAIL"
        print(f"  {status}: {english!r} and {hinglish!r} -> {intent}")
        if not same:
            failed += 1

    print("Checking pause and resume stay explicit...")
    plan_cases = (
        ("pause", "Playing", "pause"),
        ("pause", "Paused", "noop"),
        ("resume", "Paused", "resume"),
        ("resume", "Playing", "noop"),
        ("next", "Playing", "next"),
        ("previous", "Playing", "previous"),
    )
    for action, status, expected in plan_cases:
        got = planned_control(action, status)
        if got != expected:
            failed += 1
            print(f"  FAIL: {action} while {status} -> {got}, expected {expected}")
        else:
            print(f"  PASS: {action} while {status} -> {expected}")

    print("Checking fake pause, resume, next, and previous...")
    player = FakePlayer()
    pause = apply_control(
        "pause",
        reader=player.read,
        session_sender=player.send_session,
        key_sender=player.send_key,
        settle_seconds=0,
        wait_seconds=0,
    )
    pause_again = apply_control(
        "pause",
        reader=player.read,
        session_sender=player.send_session,
        key_sender=player.send_key,
        settle_seconds=0,
        wait_seconds=0,
    )
    resume = apply_control(
        "resume",
        reader=player.read,
        session_sender=player.send_session,
        key_sender=player.send_key,
        settle_seconds=0,
        wait_seconds=0,
    )
    resume_again = apply_control(
        "resume",
        reader=player.read,
        session_sender=player.send_session,
        key_sender=player.send_key,
        settle_seconds=0,
        wait_seconds=0,
    )
    nxt = apply_control(
        "next",
        reader=player.read,
        session_sender=player.send_session,
        key_sender=player.send_key,
        settle_seconds=0,
        wait_seconds=0,
    )
    prev = apply_control(
        "previous",
        reader=player.read,
        session_sender=player.send_session,
        key_sender=player.send_key,
        settle_seconds=0,
        wait_seconds=0,
    )
    fake_checks = (
        ("pause", pause["ok"] and pause["after"]["status"] == "Paused" and pause["plan"] == "pause"),
        ("pause again stays paused", pause_again["ok"] and pause_again["plan"] == "noop"),
        ("resume", resume["ok"] and resume["after"]["status"] == "Playing"),
        ("resume again stays playing", resume_again["ok"] and resume_again["plan"] == "noop"),
        ("next", nxt["ok"] and nxt["after"]["title"] == "Radio Song"),
        ("previous", prev["ok"] and prev["after"]["title"] == "Believer"),
        ("no media key when the session accepts the command", player.key_calls == []),
    )
    for name, ok in fake_checks:
        status = "PASS" if ok else "FAIL"
        print(f"  {status}: {name}")
        if not ok:
            failed += 1

    print("Checking media-key fallback when the session rejects the command...")
    fallback = FakePlayer()
    fallback.session_works = False
    paused = apply_control(
        "pause",
        reader=fallback.read,
        session_sender=fallback.send_session,
        key_sender=fallback.send_key,
        settle_seconds=0,
        wait_seconds=0,
    )
    if paused["ok"] and fallback.key_calls == ["pause"] and paused["how"] == "media_key":
        print("  PASS: pause fell back to the media key")
    else:
        failed += 1
        print(f"  FAIL: fallback how={paused['how']} keys={fallback.key_calls}")

    print("Checking which-one answers without Reaper...")
    choice = SongDecision(
        action="ask_choice",
        options=[
            Track(id="1", uri="https://music.youtube.com/watch?v=one", name="Mudda", artists=["Singer A"]),
            Track(id="2", uri="https://music.youtube.com/watch?v=two", name="Munda", artists=["Singer B"]),
        ],
        reply="Kaunsa, sir?",
    )
    answer_cases = (
        (["Singer B"], "Munda"),
        (["first"], "Mudda"),
        (["pehla"], "Mudda"),
        (["pahla"], "Mudda"),
        (["पहले"], "Mudda"),
        (["pehle wala"], "Mudda"),
        (["second"], "Munda"),
        (["doosra"], "Munda"),
        (["dusra"], "Munda"),
        (["दूसरे"], "Munda"),
        (["doosre wala"], "Munda"),
        (["cancel"], "cancel"),
        (["rehne do"], "cancel"),
        (["maybe later"], None),
    )
    for heard, expected in answer_cases:
        got = interpret_answer(heard, choice, commands)
        label = got.name if isinstance(got, Track) else got
        if label != expected:
            failed += 1
            print(f"  FAIL: {heard!r} -> {label!r}, expected {expected!r}")
        else:
            print(f"  PASS: {heard!r} -> {expected!r}")

    print("Checking the Hope first-choice case...")
    hope_choice = SongDecision(
        action="ask_choice",
        options=[
            Track(
                id="hope-xxxtentacion",
                uri="https://music.youtube.com/watch?v=hope-xxxtentacion",
                name="Hope",
                artists=["XXXTENTACION"],
            ),
            Track(
                id="hope-kalam",
                uri="https://music.youtube.com/watch?v=hope-kalam",
                name="Hope",
                artists=["KALAM INK", "CJ CHIRAG"],
            ),
        ],
        reply="Kaunsa, sir? Pehla Hope by XXXTENTACION, ya doosra Hope by KALAM INK, CJ CHIRAG?",
    )
    heard_first = interpret_answer(["pahla", "पहले"], hope_choice, commands)
    if isinstance(heard_first, Track) and heard_first.id == "hope-xxxtentacion":
        print("  PASS: pahla | पहले plays the first offered Hope by XXXTENTACION")
    else:
        failed += 1
        label = heard_first.id if isinstance(heard_first, Track) else heard_first
        print(f"  FAIL: pahla | पहले chose {label!r}")
    resolved_first = resolve_choice(
        hope_choice,
        listen=lambda: {"status": "heard", "transcripts": ["pahla", "पहले"]},
        speak=lambda _text: None,
        commands=commands,
    )
    resolved_track = resolved_first.get("track")
    if (
        resolved_first.get("action") == "play"
        and isinstance(resolved_track, Track)
        and resolved_track.id == "hope-xxxtentacion"
    ):
        print("  PASS: first uses the stored video ID of the first offered result")
    else:
        failed += 1
        print(f"  FAIL: first choice play result {resolved_first}")
    other = interpret_answer(["Maan Panu"], hope_choice, commands)
    if other == "artist:maan panu":
        print("  PASS: an answer that matches no choice can be a new artist")
    else:
        failed += 1
        print(f"  FAIL: new artist answer became {other!r}")

    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "song_memory.json"
        remember_song(
            "Hope (I-Popstar: Vol. 1)",
            "Maan Panu",
            "https://music.youtube.com/watch?v=maan",
            "maan",
            path,
            heard="hope by pahla",
        )
        saved = load_memory(path)
        aliases = []
        for item in (saved.get("songs") or {}).values():
            aliases.extend(item.get("aliases") or [])
        if any("pahla" in str(alias) for alias in aliases):
            failed += 1
            print(f"  FAIL: answer word was saved as an alias: {aliases}")
        else:
            print("  PASS: pahla is not saved as a song alias")

    print("Checking which-one listen, retry, and silence...")
    spoken: list[str] = []

    def speak(text: str) -> None:
        spoken.append(text)

    unclear_then_first = iter(
        [
            {"status": "heard", "transcripts": ["maybe later"]},
            {"status": "heard", "transcripts": ["pehla"]},
        ]
    )
    retried = resolve_choice(
        choice,
        listen=lambda: next(unclear_then_first),
        speak=speak,
        commands=commands,
    )
    if retried.get("action") == "play" and retried.get("track") is not None and retried["track"].name == "Mudda" and retried.get("attempts") == 2:
        print("  PASS: unclear answer asks once more, then pehla plays the first song")
    else:
        failed += 1
        print(f"  FAIL: retry result {retried}")

    timed = resolve_choice(
        choice,
        listen=lambda: {"status": "timeout", "transcripts": []},
        speak=speak,
        commands=commands,
    )
    if timed.get("action") == "timeout" and timed.get("track") is None and "Theek hai sir" in spoken:
        print("  PASS: 8 seconds of silence says Theek hai sir and stops waiting")
    else:
        failed += 1
        print(f"  FAIL: timeout result {timed} spoken={spoken}")

    cancelled = resolve_choice(
        choice,
        listen=lambda: {"status": "heard", "transcripts": ["rehne do"]},
        speak=speak,
        commands=commands,
    )
    if cancelled.get("action") == "cancel":
        print("  PASS: rehne do cancels the choice")
    else:
        failed += 1
        print(f"  FAIL: cancel result {cancelled}")

    class FakeClock:
        def __init__(self) -> None:
            self.now = 0.0

        def time(self) -> float:
            return self.now

        def sleep(self, seconds: float) -> None:
            self.now += seconds

    clock = FakeClock()

    def silent_chunk() -> bytes:
        clock.now += 0.25
        return b"\x00\x00" * 400

    silence = collect_answer_pcm(
        silent_chunk,
        silence_seconds=8.0,
        clock=clock.time,
        sleeper=clock.sleep,
    )
    if silence.get("status") == "timeout" and clock.now >= 8.0:
        print("  PASS: silence collector stops after 8 seconds")
    else:
        failed += 1
        print(f"  FAIL: silence collector {silence} at {clock.now}")

    clock = FakeClock()
    speech_left = {"count": 4}

    def speech_then_quiet() -> bytes:
        clock.now += 0.25
        if speech_left["count"] > 0:
            speech_left["count"] -= 1
            return b"\x00\x20" * 400
        return b"\x00\x00" * 400

    heard_pcm = collect_answer_pcm(
        speech_then_quiet,
        silence_seconds=8.0,
        clock=clock.time,
        sleeper=clock.sleep,
    )
    if heard_pcm.get("status") == "heard" and heard_pcm.get("pcm"):
        print("  PASS: speech is captured without Enter or Reaper")
    else:
        failed += 1
        print(f"  FAIL: speech collector {heard_pcm}")

    print("Checking song memory: first play asks, second play does not...")

    class MemoryCatalog:
        def search_tracks(self, query: str) -> list[Track]:
            return [
                Track(id="hope1", uri="https://music.youtube.com/watch?v=hope1", name="Hope", artists=["Xxtristanxo"]),
                Track(id="hope2", uri="https://music.youtube.com/watch?v=hope2", name="Hope", artists=["Other Singer"]),
            ]

        def liked_track_ids(self) -> set[str]:
            return set()

        def recent_track_ids(self) -> set[str]:
            return set()

    catalog = MemoryCatalog()
    memory = empty_memory()
    first = choose_song(["hope"], catalog, commands, memory=memory)
    if first.action != "ask_choice":
        failed += 1
        print(f"  FAIL: first play action was {first.action!r}")
    else:
        print("  PASS: first play asks which artist")
    memory["songs"]["hope"] = {
        "song": "Hope",
        "artist": "Xxtristanxo",
        "url": "https://music.youtube.com/watch?v=hope1",
        "video_id": "hope1",
    }
    second = choose_song(["hope"], catalog, commands, memory=memory)
    fuzzy = choose_song(["hop"], catalog, commands, memory=memory)
    if second.action == "play" and second.track is not None and second.track.id == "hope1":
        print("  PASS: second play uses the saved song without asking")
    else:
        failed += 1
        print(f"  FAIL: second play action was {second.action!r}")
    if fuzzy.action == "play" and fuzzy.track is not None and fuzzy.track.id == "hope1":
        print("  PASS: hop matches the saved Hope song")
    else:
        failed += 1
        print(f"  FAIL: fuzzy saved play action was {fuzzy.action!r}")

    named = choose_song(["hope by other singer"], catalog, commands, memory=memory)
    if named.action == "play" and named.track is not None and named.track.artist_label == "Other Singer":
        print("  PASS: play song by artist uses that artist")
    else:
        failed += 1
        print(f"  FAIL: named artist action was {named.action!r}")

    close_memory = empty_memory()
    close_memory["songs"] = {
        "love story": {
            "song": "Love Story",
            "artist": "Taylor Swift",
            "url": "https://music.youtube.com/watch?v=love1",
            "video_id": "love1",
        },
        "love me": {
            "song": "Love Me",
            "artist": "Justin Bieber",
            "url": "https://music.youtube.com/watch?v=love2",
            "video_id": "love2",
        },
    }
    close = choose_song(["love"], catalog, commands, memory=close_memory)
    if close.action == "ask_choice":
        print("  PASS: two close saved songs ask again")
    else:
        failed += 1
        print(f"  FAIL: close saved songs action was {close.action!r}")

    if route_text("Reaper galat gaana", commands).intent != "wrong_song":
        failed += 1
        print("  FAIL: galat gaana did not route to wrong_song")
    else:
        print("  PASS: galat gaana routes to wrong_song")
    if route_text("Reaper artist badlo", commands).intent != "wrong_song":
        failed += 1
        print("  FAIL: artist badlo did not route to wrong_song")
    else:
        print("  PASS: artist badlo routes to wrong_song")
    if route_text("Reaper ye gaana bhool jao", commands).intent != "forget_song":
        failed += 1
        print("  FAIL: ye gaana bhool jao did not route to forget_song")
    else:
        print("  PASS: ye gaana bhool jao routes to forget_song")
    named_forget = route_text("Reaper forget song hope", commands)
    if named_forget.intent != "forget_song" or named_forget.song_query != "hope":
        failed += 1
        print(f"  FAIL: forget song hope routed to {named_forget.intent!r} query {named_forget.song_query!r}")
    else:
        print("  PASS: forget song hope routes to forget_song before play")
    spelling_forget = route_text("Reaper hope bhool jao", commands)
    if spelling_forget.intent != "forget_song" or spelling_forget.song_query != "hope":
        failed += 1
        print(f"  FAIL: hope bhool jao routed to {spelling_forget.intent!r} query {spelling_forget.song_query!r}")
    else:
        print("  PASS: hope bhool jao forgets that song")
    mixed = route_alternatives(
        {
            "en-IN": [
                {"transcript": "Reaper play song hope"},
                {"transcript": "Reaper galat gaana"},
            ]
        },
        commands,
    )
    if mixed.intent != "wrong_song":
        failed += 1
        print(f"  FAIL: mixed alternatives chose {mixed.intent!r}")
    else:
        print("  PASS: galat gaana wins over a play alternative")

    print("Checking forget removes every spelling of the last song...")
    import tempfile

    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "song_memory.json"
        memory = empty_memory()
        memory["songs"] = {
            "hop": {
                "song": "hop",
                "artist": "Wrong Artist",
                "url": "https://music.youtube.com/watch?v=hope1",
                "video_id": "hope1",
                "aliases": ["hop"],
            },
            "hope": {
                "song": "Hope",
                "artist": "Wrong Artist",
                "url": "https://music.youtube.com/watch?v=hope1",
                "video_id": "hope1",
                "aliases": ["hope"],
            },
        }
        memory["last"] = "hope"
        save_memory(memory, path)
        before = load_memory(path)
        removed = forget_song("", path)
        after = load_memory(path)
        if before.get("last") != "hope" or "hop" not in (before.get("songs") or {}):
            failed += 1
            print("  FAIL: test memory was not saved under hop and hope")
        elif after.get("songs"):
            failed += 1
            print(f"  FAIL: leftover saved songs {after.get('songs')}")
        elif not removed:
            failed += 1
            print("  FAIL: forget last removed nothing")
        else:
            print("  PASS: forget last removes hop and hope")
        missing = forget_song("hope", path)
        if forgotten_reply(missing) != "Sir, woh gaana saved nahi tha":
            failed += 1
            print(f"  FAIL: missing forget reply was {forgotten_reply(missing)!r}")
        else:
            print("  PASS: missing song says it was not saved")
        remember_song("Hope", "Wrong Artist", "https://music.youtube.com/watch?v=hope1", "hope1", path, heard="hop")
        named_removed = forget_song("hope", path)
        if not named_removed or load_memory(path).get("songs"):
            failed += 1
            print("  FAIL: forget song hope did not remove the saved song")
        else:
            print("  PASS: forget song hope removes the saved song")
            print(f"  PASS: removed reply {forgotten_reply(named_removed)!r}")

    rejected = choose_song(["hope"], catalog, commands, memory=empty_memory(), reject_artist="Wrong Artist")
    first_artist = rejected.options[0].artist_label if rejected.options else ""
    if rejected.action == "ask_choice" and first_artist != "Wrong Artist":
        print("  PASS: galat gaana does not offer the rejected artist first")
    else:
        failed += 1
        print(f"  FAIL: rejected artist was offered first as {first_artist!r}")

    print("Checking the shared question waiter...")
    from core.ask import ask_did_you_mean, ask_song_name, ask_yes_no

    song_answer = ask_song_name(
        speak=speak,
        listen=lambda: {"status": "heard", "transcripts": ["Hope"]},
        commands=commands,
    )
    if song_answer.get("action") == "song" and song_answer.get("heard") == "hope":
        print("  PASS: play song with no name waits, then accepts the song name")
    else:
        failed += 1
        print(f"  FAIL: song name answer {song_answer}")

    silent_song = ask_song_name(
        speak=speak,
        listen=lambda: {"status": "timeout", "transcripts": []},
        commands=commands,
    )
    if silent_song.get("action") == "timeout" and silent_song.get("reply") == "Theek hai sir":
        print("  PASS: silence after Kaunsa gaana says Theek hai sir and does nothing")
    else:
        failed += 1
        print(f"  FAIL: silent song question {silent_song}")

    cancelled_song = ask_song_name(
        speak=speak,
        listen=lambda: {"status": "heard", "transcripts": ["rehne do"]},
        commands=commands,
    )
    if cancelled_song.get("action") == "cancel":
        print("  PASS: rehne do ends Kaunsa gaana")
    else:
        failed += 1
        print(f"  FAIL: cancel song question {cancelled_song}")

    unclear_song = ask_song_name(
        speak=speak,
        listen=lambda: {"status": "heard", "transcripts": ["maybe later"]},
        commands=commands,
    )
    if unclear_song.get("action") == "unclear" and unclear_song.get("attempts") == 2:
        print("  PASS: unclear song answer is not treated as a song or a new command")
    else:
        failed += 1
        print(f"  FAIL: unclear song question {unclear_song}")

    yes = ask_yes_no(
        "Band karun, sir?",
        speak=speak,
        listen=lambda: {"status": "heard", "transcripts": ["ji kar do"]},
        commands=commands,
    )
    no = ask_yes_no(
        "Delete karun, sir?",
        speak=speak,
        listen=lambda: {"status": "heard", "transcripts": ["mat karo"]},
        commands=commands,
    )
    if yes.get("action") == "yes" and no.get("action") == "no":
        print("  PASS: haan ji kar do and nahi mat karo answer a confirmation")
    else:
        failed += 1
        print(f"  FAIL: confirmation answers yes={yes} no={no}")

    meant = ask_did_you_mean(
        "Hope",
        "XXXTENTACION",
        speak=speak,
        listen=lambda: {"status": "heard", "transcripts": ["haan"]},
        commands=commands,
    )
    if meant.get("action") == "yes":
        print("  PASS: Did you mean waits and accepts haan")
    else:
        failed += 1
        print(f"  FAIL: did you mean {meant}")

    print("Checking control replies...")
    replies = commands.get("replies") or {}
    for key in ("paused", "resumed", "next", "previous", "control_failed"):
        if replies.get(key):
            print(f"  PASS: reply {key}")
        else:
            failed += 1
            print(f"  FAIL: missing reply {key}")

    if failed:
        print(f"FAIL: {failed} check(s) failed.")
        return 1
    print("PASS: every automated Step 7 check matched.")
    return 0


def connect_client() -> SpotifyClient:
    settings = ensure_local_config()
    client = SpotifyClient(settings)
    print("music_service is ytmusic. Play opens a YouTube Music watch URL in the default browser.")
    print("No Spotify or Google password is requested or stored.")
    print("Pause, resume, next, and previous press the YouTube Music player buttons first.")
    return client


def play_query(client: SpotifyClient, query: str, queries: list[str] | None = None) -> int:
    print(f"Play query: {query or '(none)'}")
    if not (query or queries):
        from core.ask import ask_song_name

        answered = ask_song_name(speak=speak_or_print)
        song = str(answered.get("heard") or "").strip()
        if answered.get("action") != "song" or not song:
            print(f"No song played: {answered.get('reply') or answered.get('action')}")
            return 0
        query = song
        queries = [song]
    try:
        result = client.play_query_with_choice(
            query,
            open_browser=True,
            queries=queries,
            speak=speak_or_print,
        )
    except (SpotifyError, YouTubeMusicError) as error:
        speak_or_print("Sorry sir, yeh gaana nahi mila")
        print(f"FAIL: {error}")
        return 1
    print(f"Chosen song: {result.get('title')}")
    print(f"Watch URL: {result.get('url')}")
    if result.get("choice_transcripts"):
        print("Choice heard: " + " | ".join(str(item) for item in result.get("choice_transcripts") or []))
    if result.get("action") != "play":
        print(f"Song was not played: {result.get('reason') or result.get('action') or 'unknown reason'}")
        if result.get("reply"):
            speak_or_print(str(result.get("reply")))
        return 0
    speak_or_print("Ji sir, abhi chalati hoon!")
    return 0


def run_control(client: SpotifyClient, action: str, commands: dict[str, Any], speak: bool) -> int:
    try:
        result = client.control(action)
    except RuntimeError as error:
        print(f"FAIL: {error}")
        if speak:
            speak_or_print(control_reply(commands, action, False))
        return 1
    print(f"Control: {action}")
    print(f"Plan: {result.get('plan')} via {result.get('how')}")
    print(f"Before: {result.get('before_label')}")
    print(f"After: {result.get('after_label')}")
    ok = bool(result.get("ok"))
    print("PASS" if ok else "FAIL")
    if speak:
        speak_or_print(control_reply(commands, action, ok))
    return 0 if ok else 1


def run_live() -> int:
    client = connect_client()
    commands = load_commands()
    print("Step 7 live test: play one song, then pause, resume, next, and previous.")
    try:
        played = client.play_query("Believer by Imagine Dragons", open_browser=True)
    except (SpotifyError, YouTubeMusicError) as error:
        print(f"FAIL: {error}")
        return 1
    print(f"Chosen song: {played.get('title')}")
    print(f"Watch URL: {played.get('url')}")
    if played.get("action") != "play":
        print("FAIL: could not open a YouTube Music song for the control test.")
        return 1

    before = ensure_playing()
    print(f"Now playing: {session_label(before)}")
    print(f"Player buttons: {player_buttons()}")
    if player_status() != "playing" and str(before.get("status") or "").lower() != "playing":
        print("FAIL: YouTube Music did not start playing.")
        return 1

    failed = 0
    for action in CONTROL_INTENTS:
        print()
        if run_control(client, action, commands, speak=False) != 0:
            failed += 1
        if action == "pause":
            print()
            print("Pause again should leave the song paused.")
            again = client.control("pause")
            stayed = again.get("plan") == "noop" and str(again.get("after", {}).get("status") or "").lower() in {
                "paused",
                "stopped",
                "closed",
            }
            print(f"After second pause: {again.get('after_label')}")
            if stayed:
                print("PASS: second pause stayed paused")
            else:
                failed += 1
                print("FAIL: second pause did not stay paused")

    stop_watching()
    print()
    if failed:
        print(f"FAIL: {failed} live control check(s) failed.")
        return 1
    print("PASS: pause, resume, next, and previous changed YouTube Music playback.")
    return 0


def test_text(text: str, play: bool) -> int:
    commands = load_commands()
    result = route_text(text, commands)
    log_route(result)
    print(f"Heard: {result.transcript}")
    print(f"Intent: {result.intent}")
    if result.ignored:
        print("Ignored: wake word was not heard.")
        return 0
    if result.needs_song:
        if not play:
            print("Would ask Kaunsa gaana, sir? and wait for the answer.")
            return 0
        return play_query(connect_client(), "", queries=[])
    if result.intent in CONTROL_INTENTS:
        if not play:
            print(f"Would run playback control {result.intent}.")
            print(f"Current session: {session_label()}")
            return 0
        return run_control(connect_client(), str(result.intent), commands, speak=True)
    if result.intent == "forget_song":
        if not play:
            print("Would forget the saved song.")
            return 0
        forgotten = connect_client().forget_last(result.song_query)
        speak_or_print(str(forgotten.get("reply") or "Sir, woh gaana saved nahi tha"))
        return 0
    if result.intent == "wrong_song":
        if not play:
            print("Would clear the saved artist and ask again.")
            return 0
        play_result = connect_client().replay_after_wrong(speak=speak_or_print)
        print(f"Wrong song replay: {play_result.get('action')} {play_result.get('title')}")
        return 0
    if result.intent != "play":
        if result.reply:
            print(f"Reply: {result.reply}")
        return 0
    queries = play_song_queries(result, commands)
    query = best_query(queries)
    if not play:
        print(f"Song query: {query or '(none)'}")
        return 0
    return play_query(connect_client(), query, queries=queries)


def test_microphone(seconds: float) -> int:
    if sys.platform != "win32":
        print("This playback-control test is for Windows.")
        return 1
    inputs, _outputs = list_devices()
    if inputs < 1:
        print("FAIL: No microphone was found. Plug in or enable a mic, then run this test again.")
        return 1

    client = connect_client()
    commands = load_commands()
    print("Reaper Step 7: pause, resume, next, and previous by voice")
    print("First play a song, then say a control command. Try:")
    for phrase in TEST_PHRASES:
        print(f"  {phrase}")
    print("Say Reaper stop or press Ctrl+C to stop.")
    print()

    try:
        while True:
            try:
                input("Press Enter, then say one command...")
            except EOFError:
                print("No keyboard input was available, so recording will start now.")
            print("Recording... speak now.")
            pcm = record_seconds(seconds)
            boosted, _gain, original_peak, _boosted_peak = amplify_pcm(pcm)
            save_wav(OUTPUT_PATH, boosted)
            print(f"Original peak level: {original_peak} / 32767")
            results = transcribe_wav(OUTPUT_PATH)
            routed = route_alternatives(results, commands)
            log_route(routed)
            print(f"Heard: {routed.transcript or '(nothing)'}")
            if routed.alternatives:
                print("Alternatives: " + " | ".join(routed.alternatives))
            if routed.ignored:
                print("Ignored: wake word was not heard.")
                print()
                continue
            if routed.intent == "stop":
                stop_watching()
                print("Stopping Reaper.")
                return 0
            if routed.needs_song:
                play_query(client, "", queries=[])
                print()
                continue
            if routed.intent in CONTROL_INTENTS:
                run_control(client, str(routed.intent), commands, speak=True)
                print()
                continue
            if routed.intent == "forget_song":
                forgotten = client.forget_last(routed.song_query)
                speak_or_print(str(forgotten.get("reply") or "Sir, woh gaana saved nahi tha"))
                print()
                continue
            if routed.intent == "wrong_song":
                play_result = client.replay_after_wrong(speak=speak_or_print)
                print(f"Wrong song replay: {play_result.get('action')} {play_result.get('title')}")
                print()
                continue
            if routed.intent != "play":
                speak_or_print("Sorry sir, yeh abhi nahi aata")
                print()
                continue
            queries = play_song_queries(routed, commands)
            query = best_query(queries)
            play_query(client, query, queries=queries)
            print()
    except KeyboardInterrupt:
        print()
        stop_watching()
        print("Stopped.")
        return 0
    except (RuntimeError, SpotifyError, YouTubeMusicError) as error:
        print(f"FAIL: {error}")
        return 1


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Test pause, resume, next, and previous.")
    parser.add_argument("--check", action="store_true", help="Run the automated Step 7 checks.")
    parser.add_argument("--verbose", action="store_true", help="Print every automated check.")
    parser.add_argument("--live", action="store_true", help="Play one song and send each control.")
    parser.add_argument("--session", action="store_true", help="Print the current Windows media session.")
    parser.add_argument("--text", help="Route one typed phrase. Add --play to run the control.")
    parser.add_argument("--play", action="store_true", help="With --text, play the song or run the control.")
    parser.add_argument(
        "--seconds",
        type=float,
        default=DEFAULT_SECONDS,
        help=f"How long to record, in seconds (default: {DEFAULT_SECONDS}).",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    if args.check:
        from core.check_output import quiet_checks

        with quiet_checks(args.verbose):
            return run_checks()
    if args.session:
        print(session_label())
        return 0
    if args.live:
        return run_live()
    if args.text:
        return test_text(args.text, play=args.play)
    if args.seconds <= 0:
        print("Recording length must be greater than 0 seconds.")
        return 1
    from core.check_output import quiet_checks

    with quiet_checks(args.verbose):
        check_status = run_checks()
    if check_status != 0:
        return check_status
    print()
    return test_microphone(args.seconds)


if __name__ == "__main__":
    sys.exit(main())
