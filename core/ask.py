"""Ask a question and wait for the answer. Every skill question uses this."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from core.answer_listen import listen_for_speech
from core.intent import contains_phrase, load_commands, normalize, reply_text, word_list
from core.runtime import write_log
from core.song_match import SongDecision, Track, interpret_answer, reply_template

ListenFn = Callable[[], dict[str, Any]]
SpeakFn = Callable[[str], None]
MatchFn = Callable[[list[str]], Any]

UNCLEAR = {"maybe", "later", "maybe later", "pata nahi", "samajh nahi", "kya", "hmm", "huh"}
DONE_REPLY = "Theek hai sir"


@dataclass
class AcceptedAnswer:
    name: str
    phrases: list[str] = field(default_factory=list)
    free_text: bool = False


def yes_phrases(commands: dict[str, Any] | None = None) -> list[str]:
    catalog = commands or load_commands()
    phrases = word_list(catalog, "confirm_yes")
    for extra in ("ji", "kar do", "haan kar do", "जी", "कर दो"):
        if extra not in phrases:
            phrases.append(extra)
    return phrases


def no_phrases(commands: dict[str, Any] | None = None) -> list[str]:
    catalog = commands or load_commands()
    phrases = word_list(catalog, "confirm_no")
    for extra in ("mat karo", "मत करो"):
        if extra not in phrases:
            phrases.append(extra)
    return phrases


def cancel_phrases(commands: dict[str, Any] | None = None) -> list[str]:
    catalog = commands or load_commands()
    return word_list(catalog, "choice_cancel")


def phrase_hit(text: str, phrases: list[str]) -> bool:
    normalized = normalize(text)
    return any(contains_phrase(normalized, normalize(phrase)) for phrase in phrases if normalize(phrase))


def match_accepted(
    transcripts: list[str],
    accepted: list[AcceptedAnswer],
    commands: dict[str, Any] | None = None,
) -> tuple[str, str] | None:
    """Return (answer name, heard text). Cancel always wins. Unclear returns None."""
    catalog = commands or load_commands()
    texts = [normalize(item) for item in transcripts if normalize(item)]
    if not texts:
        return None
    cancels = cancel_phrases(catalog)
    for text in texts:
        if phrase_hit(text, cancels):
            return "cancel", text
    for answer in accepted:
        if answer.name == "cancel" or answer.free_text:
            continue
        for text in texts:
            if phrase_hit(text, answer.phrases):
                return answer.name, text
    free = next((answer for answer in accepted if answer.free_text), None)
    if free is None:
        return None
    blocked = set(UNCLEAR)
    blocked.update(yes_phrases(catalog))
    blocked.update(no_phrases(catalog))
    blocked.update(cancels)
    for answer in accepted:
        blocked.update(normalize(phrase) for phrase in answer.phrases)
    for text in texts:
        if text and text not in blocked:
            return free.name, text
    return None


def ask_question(
    question: str,
    accepted: list[AcceptedAnswer] | None = None,
    *,
    speak: SpeakFn | None = None,
    listen: ListenFn | None = None,
    commands: dict[str, Any] | None = None,
    matcher: MatchFn | None = None,
    handlers: dict[str, Callable[[str], Any]] | None = None,
) -> dict[str, Any]:
    """Speak the question, listen at once, and retry once if the answer is unclear."""
    catalog = commands or load_commands()
    hear = listen or listen_for_speech
    say = speak or (lambda _text: None)
    choices = accepted or []
    attempts = 0
    done = reply_text(catalog, "choice_timeout") or DONE_REPLY

    def classify(transcripts: list[str]) -> tuple[str, str] | None:
        if matcher is not None:
            matched = matcher(transcripts)
            if matched is None:
                return None
            if isinstance(matched, Track):
                return "choice", matched.name
            return str(matched), str(matched)
        return match_accepted(transcripts, choices, catalog)

    while attempts < 2:
        attempts += 1
        if question:
            say(question)
        heard = hear()
        status = str(heard.get("status") or "")
        transcripts = [str(item) for item in heard.get("transcripts") or [] if str(item).strip()]
        heard_text = " | ".join(transcripts)
        write_log(f"answer status={status or 'none'} heard={heard_text!r} question={question!r}")
        if status == "timeout" or not transcripts:
            write_log(f"answer rejected reason=timeout heard={heard_text!r}")
            say(done)
            return {
                "action": "timeout",
                "answer": "",
                "heard": "",
                "reply": done,
                "transcripts": transcripts,
                "attempts": attempts,
                "result": None,
            }
        matched = classify(transcripts)
        if matched is None:
            write_log(f"answer rejected reason=unclear heard={heard_text!r}")
            continue
        name, heard_text = matched
        if name in {"cancel", "no"} and name == "cancel":
            write_log(f"answer rejected reason=cancel heard={heard_text!r}")
            say(done)
            return {
                "action": "cancel",
                "answer": "cancel",
                "heard": heard_text,
                "reply": done,
                "transcripts": transcripts,
                "attempts": attempts,
                "result": None,
            }
        result = None
        if handlers and name in handlers:
            result = handlers[name](heard_text)
        return {
            "action": name,
            "answer": name,
            "heard": heard_text,
            "reply": "",
            "transcripts": transcripts,
            "attempts": attempts,
            "result": result,
            "matched": matched,
        }

    write_log("answer rejected reason=unclear after retry")
    say(done)
    return {
        "action": "unclear",
        "answer": "",
        "heard": "",
        "reply": done,
        "transcripts": [],
        "attempts": attempts,
        "result": None,
    }


def ask_song_name(
    *,
    speak: SpeakFn | None = None,
    listen: ListenFn | None = None,
    commands: dict[str, Any] | None = None,
) -> dict[str, Any]:
    catalog = commands or load_commands()
    question = reply_text(catalog, "ask_song") or "Kaunsa gaana, sir?"
    return ask_question(
        question,
        [AcceptedAnswer(name="song", free_text=True)],
        speak=speak,
        listen=listen,
        commands=catalog,
    )


def ask_yes_no(
    question: str,
    *,
    speak: SpeakFn | None = None,
    listen: ListenFn | None = None,
    commands: dict[str, Any] | None = None,
) -> dict[str, Any]:
    catalog = commands or load_commands()
    return ask_question(
        question,
        [
            AcceptedAnswer(name="yes", phrases=yes_phrases(catalog)),
            AcceptedAnswer(name="no", phrases=no_phrases(catalog)),
        ],
        speak=speak,
        listen=listen,
        commands=catalog,
    )


def ask_did_you_mean(
    song: str,
    artist: str,
    *,
    speak: SpeakFn | None = None,
    listen: ListenFn | None = None,
    commands: dict[str, Any] | None = None,
) -> dict[str, Any]:
    catalog = commands or load_commands()
    question = reply_template(
        catalog,
        "did_you_mean",
        "Yeh sahi hai, sir?",
    )
    return ask_yes_no(question, speak=speak, listen=listen, commands=catalog)


def resolve_choice(
    decision: SongDecision,
    *,
    listen: ListenFn | None = None,
    speak: SpeakFn | None = None,
    commands: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Ask which song through the shared question waiter."""
    catalog = commands or load_commands()

    def matcher(transcripts: list[str]) -> Any:
        return interpret_answer(transcripts, decision, catalog)

    asked = ask_question(
        decision.reply,
        speak=speak,
        listen=listen,
        commands=catalog,
        matcher=matcher,
    )
    action = str(asked.get("action") or "")
    transcripts = asked.get("transcripts") or []
    if action == "timeout":
        return {
            "action": "timeout",
            "track": None,
            "reply": asked.get("reply") or DONE_REPLY,
            "transcripts": transcripts,
            "attempts": asked.get("attempts"),
        }
    if action in {"cancel", "unclear"}:
        return {
            "action": "cancel" if action == "cancel" else "unclear",
            "track": None,
            "reply": asked.get("reply") or DONE_REPLY,
            "transcripts": transcripts,
            "attempts": asked.get("attempts"),
        }
    answer = interpret_answer([str(item) for item in transcripts], decision, catalog)
    if answer == "cancel" or answer == "no":
        return {
            "action": "cancel",
            "track": None,
            "reply": asked.get("reply") or DONE_REPLY,
            "transcripts": transcripts,
            "attempts": asked.get("attempts"),
        }
    if isinstance(answer, Track):
        return {
            "action": "play",
            "track": answer,
            "reply": "",
            "transcripts": transcripts,
            "attempts": asked.get("attempts"),
        }
    if isinstance(answer, str) and answer.startswith("artist:"):
        return {
            "action": "other_artist",
            "track": None,
            "artist": answer.split(":", 1)[1].strip(),
            "reply": "",
            "transcripts": transcripts,
            "attempts": asked.get("attempts"),
        }
    if answer == "yes":
        return {
            "action": "yes",
            "track": decision.track,
            "reply": "",
            "transcripts": transcripts,
            "attempts": asked.get("attempts"),
        }
    return {
        "action": "unclear",
        "track": None,
        "reply": DONE_REPLY,
        "transcripts": transcripts,
        "attempts": asked.get("attempts"),
    }
