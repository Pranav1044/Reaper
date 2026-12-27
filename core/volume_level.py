"""Parse exact YouTube Music volume levels from English, Hindi, and digits."""

from __future__ import annotations

import re

ONES = {
    "zero": 0,
    "oh": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
    "shunya": 0,
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "chaar": 4,
    "panch": 5,
    "paanch": 5,
    "che": 6,
    "chhe": 6,
    "chhah": 6,
    "saat": 7,
    "aath": 8,
    "nau": 9,
    "das": 10,
    "gyarah": 11,
    "gyara": 11,
    "barah": 12,
    "bara": 12,
    "terah": 13,
    "tera": 13,
    "chaudah": 14,
    "chauda": 14,
    "pandrah": 15,
    "pandra": 15,
    "solah": 16,
    "sola": 16,
    "satrah": 17,
    "satra": 17,
    "atharah": 18,
    "athara": 18,
    "unnees": 19,
    "unnis": 19,
    "शून्य": 0,
    "एक": 1,
    "दो": 2,
    "तीन": 3,
    "चार": 4,
    "पांच": 5,
    "पाँच": 5,
    "छह": 6,
    "सात": 7,
    "आठ": 8,
    "नौ": 9,
    "दस": 10,
    "ग्यारह": 11,
    "बारह": 12,
    "तेरह": 13,
    "चौदह": 14,
    "पंद्रह": 15,
    "पन्द्रह": 15,
    "सोलह": 16,
    "सत्रह": 17,
    "अठारह": 18,
    "उन्नीस": 19,
}

TENS = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
    "bees": 20,
    "tees": 30,
    "chaalees": 40,
    "chalis": 40,
    "chalees": 40,
    "pachaas": 50,
    "pachas": 50,
    "pachhas": 50,
    "saath": 60,
    "sath": 60,
    "sattar": 70,
    "assi": 80,
    "nabbe": 90,
    "बीस": 20,
    "तीस": 30,
    "चालीस": 40,
    "पचास": 50,
    "साठ": 60,
    "सत्तर": 70,
    "अस्सी": 80,
    "नब्बे": 90,
}

HINDI_TENS_ONES = {
    20: ("इक्कीस", "बाईस", "तेईस", "चौबीस", "पच्चीस", "छब्बीस", "सत्ताईस", "अट्ठाईस", "उनतीस"),
    30: ("इकतीस", "बत्तीस", "तैंतीस", "चौंतीस", "पैंतीस", "छत्तीस", "सैंतीस", "अड़तीस", "उनतालीस"),
    40: ("इकतालीस", "बयालीस", "तैंतालीस", "चौवालीस", "पैंतालीस", "छियालीस", "सैंतालीस", "अड़तालीस", "उनचास"),
    50: ("इक्यावन", "बावन", "तिरेपन", "चौवन", "पचपन", "छप्पन", "सत्तावन", "अट्ठावन", "उनसठ"),
    60: ("इकसठ", "बासठ", "तिरेसठ", "चौंसठ", "पैंसठ", "छियासठ", "सड़सठ", "अड़सठ", "उनहत्तर"),
    70: ("इकहत्तर", "बहत्तर", "तिहत्तर", "चौहत्तर", "पचहत्तर", "छिहत्तर", "सतहत्तर", "अठहत्तर", "उनासी"),
    80: ("इक्यासी", "बयासी", "तिरासी", "चौरासी", "पचासी", "छियासी", "सत्तासी", "अट्ठासी", "नवासी"),
    90: ("इक्यानवे", "बानवे", "तिरानवे", "चौरानवे", "पचानवे", "छियानवे", "सत्तानवे", "अट्ठानवे", "निन्यानवे"),
}

ROMAN_TENS_ONES = {
    20: ("ikkees", "baees", "teis", "chaubees", "pachchees", "chhabbees", "sattaees", "atthaees", "untees"),
    30: ("ikattees", "battees", "taintees", "chauntees", "paintees", "chhattees", "saintees", "adtees", "untaalees"),
    40: ("iktaalees", "bayaalees", "taintaalees", "chawaalees", "paintaalees", "chhiyaalees", "saintaalees", "adtaalees", "unchaas"),
    50: ("ikyaavan", "baavan", "tirepan", "chauvan", "pachpan", "chhappan", "sattavan", "atthaavan", "unsath"),
    60: ("iksath", "baasath", "tiresath", "chaunsath", "painsath", "chhiyasath", "sadsath", "adsath", "unhattar"),
    70: ("ikhattar", "bahattar", "tihattar", "chauhattar", "pachhattar", "chhihattar", "sathattar", "athhattar", "unasi"),
    80: ("ikyaasi", "bayaasi", "tiraasi", "chauraasi", "pachaasi", "chhiyaasi", "sattaasi", "atthaasi", "navaasi"),
    90: ("ikyaanave", "baanave", "tiraanave", "chauraanave", "pachaanave", "chhiyaanave", "sattaanave", "atthaanave", "ninyaanave"),
}

HUNDRED = {"hundred", "sau", "सौ"}
UP_WORDS = {"badhao", "badha", "up", "increase", "बढ़ाओ", "बढ़ा"}
DOWN_WORDS = {"kam", "down", "decrease", "कम"}
SET_HINTS = {
    "awaaz",
    "volume",
    "sound",
    "karo",
    "kar",
    "set",
    "percent",
    "percentage",
    "आवाज़",
    "आवाज",
    "करो",
    "कर",
}
AMBIGUOUS_TWO = {"do", "दो"}
DIGITS = re.compile(r"^\d{1,3}$")


def _fill_compounds() -> None:
    for ten, words in ROMAN_TENS_ONES.items():
        for offset, word in enumerate(words, start=1):
            ONES[word] = ten + offset
    for ten, words in HINDI_TENS_ONES.items():
        for offset, word in enumerate(words, start=1):
            ONES[word] = ten + offset
    for ten_word, ten in list(TENS.items()):
        for one_word, one in list(ONES.items()):
            if one < 1 or one > 9:
                continue
            ONES[f"{ten_word} {one_word}"] = ten + one
            ONES[f"{ten_word}-{one_word}"] = ten + one


_fill_compounds()
ONES["hundred"] = 100
ONES["sau"] = 100
ONES["सौ"] = 100
ONES["ek sau"] = 100
ONES["one hundred"] = 100
ONES["एक सौ"] = 100


def parse_number_token(
    words: list[str],
    index: int,
    *,
    allow_ambiguous_two: bool = True,
) -> tuple[int, int] | None:
    if index >= len(words):
        return None
    word = words[index]
    if not allow_ambiguous_two and word in AMBIGUOUS_TWO:
        return None
    if DIGITS.match(word):
        value = int(word)
        if 0 <= value <= 100:
            return value, index + 1
        return None
    if index + 1 < len(words):
        pair = f"{word} {words[index + 1]}"
        if pair in ONES:
            return ONES[pair], index + 2
        next_word = words[index + 1]
        if (
            word in TENS
            and next_word in ONES
            and 1 <= ONES[next_word] <= 9
            and (allow_ambiguous_two or next_word not in AMBIGUOUS_TWO)
        ):
            return TENS[word] + ONES[next_word], index + 2
        if word in {"one", "ek", "एक"} and next_word in HUNDRED:
            return 100, index + 2
    if word in ONES:
        return ONES[word], index + 1
    if word in TENS:
        return TENS[word], index + 1
    if word in HUNDRED:
        return 100, index + 1
    return None


def find_level(text: str, *, allow_ambiguous_two: bool = True) -> int | None:
    words = text.split()
    for index in range(len(words)):
        parsed = parse_number_token(
            words,
            index,
            allow_ambiguous_two=allow_ambiguous_two,
        )
        if parsed is None:
            continue
        value, _end = parsed
        return value
    return None


def parse_volume_command(text: str) -> tuple[str, float | None] | None:
    """Return (intent, level) for an exact or relative volume phrase."""
    spoken = " ".join(str(text or "").split())
    if not spoken:
        return None
    words = spoken.split()
    has_up = any(word in UP_WORDS for word in words) or "volume up" in spoken or "increase volume" in spoken
    has_down = any(word in DOWN_WORDS for word in words) or "volume down" in spoken or "decrease volume" in spoken
    has_volume_word = any(word in {"awaaz", "volume", "sound", "आवाज़", "आवाज"} for word in words)
    has_percent = any(word in {"percent", "percentage", "pratishat", "प्रतिशत"} for word in words)
    has_karo = "karo" in words or "करो" in words
    if has_up and not has_down:
        level = find_level(spoken, allow_ambiguous_two=False)
        return "volume_up", float(level) if level is not None else None
    if has_down and not has_up:
        level = find_level(spoken, allow_ambiguous_two=False)
        return "volume_down", float(level) if level is not None else None
    level = find_level(spoken, allow_ambiguous_two=has_volume_word)
    if level is None:
        return None
    if has_volume_word or has_percent or has_karo:
        return "volume_set", float(level)
    return None
