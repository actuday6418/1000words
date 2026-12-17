#!/usr/bin/env python3
"""Download word audio files from lenguia.com with SQLite tracking,
respectful pacing, exponential backoff on HTTP 429, and structured logging.
"""

import argparse
import json
import logging
import re
import sqlite3
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Transliteration / slugification ported from lenguia.com's frontend bundle
# ---------------------------------------------------------------------------

_HIRAGANA_1 = {
    "あ": "a", "い": "i", "う": "u", "え": "e", "お": "o",
    "か": "ka", "き": "ki", "く": "ku", "け": "ke", "こ": "ko",
    "が": "ga", "ぎ": "gi", "ぐ": "gu", "げ": "ge", "ご": "go",
    "さ": "sa", "し": "shi", "す": "su", "せ": "se", "そ": "so",
    "ざ": "za", "じ": "ji", "ず": "zu", "ぜ": "ze", "ぞ": "zo",
    "た": "ta", "ち": "chi", "つ": "tsu", "て": "te", "と": "to",
    "だ": "da", "ぢ": "ji", "づ": "zu", "で": "de", "ど": "do",
    "な": "na", "に": "ni", "ぬ": "nu", "ね": "ne", "の": "no",
    "は": "ha", "ひ": "hi", "ふ": "fu", "へ": "he", "ほ": "ho",
    "ば": "ba", "び": "bi", "ぶ": "bu", "べ": "be", "ぼ": "bo",
    "ぱ": "pa", "ぴ": "pi", "ぷ": "pu", "ぺ": "pe", "ぽ": "po",
    "ま": "ma", "み": "mi", "む": "mu", "め": "me", "も": "mo",
    "や": "ya", "ゆ": "yu", "よ": "yo",
    "ら": "ra", "り": "ri", "る": "ru", "れ": "re", "ろ": "ro",
    "わ": "wa", "を": "o", "ん": "n",
    "ぁ": "a", "ぃ": "i", "ぅ": "u", "ぇ": "e", "ぉ": "o",
    "ゃ": "ya", "ゅ": "yu", "ょ": "yo", "ゔ": "vu",
}

_HIRAGANA_2 = {
    "きゃ": "kya", "きゅ": "kyu", "きょ": "kyo",
    "ぎゃ": "gya", "ぎゅ": "gyu", "ぎょ": "gyo",
    "しゃ": "sha", "しゅ": "shu", "しょ": "sho",
    "じゃ": "ja", "じゅ": "ju", "じょ": "jo",
    "ちゃ": "cha", "ちゅ": "chu", "ちょ": "cho",
    "にゃ": "nya", "にゅ": "nyu", "にょ": "nyo",
    "ひゃ": "hya", "ひゅ": "hyu", "ひょ": "hyo",
    "びゃ": "bya", "びゅ": "byu", "びょ": "byo",
    "ぴゃ": "pya", "ぴゅ": "pyu", "ぴょ": "pyo",
    "みゃ": "mya", "みゅ": "myu", "みょ": "myo",
    "りゃ": "rya", "りゅ": "ryu", "りょ": "ryo",
    "ふぁ": "fa", "ふぃ": "fi", "ふぇ": "fe", "ふぉ": "fo",
    "てぃ": "ti", "でぃ": "di", "うぃ": "wi", "うぇ": "we", "うぉ": "wo",
    "ゔぁ": "va", "ゔぃ": "vi", "ゔぇ": "ve", "ゔぉ": "vo",
}

_CYRILLIC_RU = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}

_CYRILLIC_UK = {
    "а": "a", "б": "b", "в": "v", "г": "h", "ґ": "g", "д": "d", "е": "e",
    "є": "ye", "ж": "zh", "з": "z", "и": "y", "і": "i", "ї": "yi", "й": "y",
    "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
    "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch",
    "ш": "sh", "щ": "shch", "ь": "", "ю": "yu", "я": "ya", "'": "", "’": "",
}

_CYRILLIC_BG = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n",
    "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
    "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sht", "ъ": "a",
    "ь": "y", "ю": "yu", "я": "ya",
}

_ARABIC = {
    "ا": "a", "أ": "a", "إ": "i", "آ": "aa", "ب": "b", "ت": "t", "ث": "th",
    "ج": "j", "ح": "h", "خ": "kh", "د": "d", "ذ": "dh", "ر": "r", "ز": "z",
    "س": "s", "ش": "sh", "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "a",
    "غ": "gh", "ف": "f", "ق": "q", "ك": "k", "ل": "l", "م": "m", "ن": "n",
    "ه": "h", "ة": "a", "و": "w", "ي": "y", "ى": "a", "ئ": "y", "ؤ": "w",
    "ء": "", "َ": "a", "ُ": "u", "ِ": "i", "ً": "an", "ٌ": "un", "ٍ": "in",
    "ْ": "", "ّ": "",
}

_URDU = {
    **_ARABIC,
    "پ": "p", "ٹ": "t", "چ": "ch", "ڈ": "d", "ڑ": "r", "ژ": "zh",
    "ک": "k", "گ": "g", "ں": "n", "ھ": "h", "ہ": "h", "ے": "e", "ی": "y",
}

_HEBREW = {
    "א": "a", "ב": "b", "ג": "g", "ד": "d", "ה": "h", "ו": "v", "ז": "z",
    "ח": "kh", "ט": "t", "י": "y", "כ": "k", "ך": "k", "ל": "l", "מ": "m",
    "ם": "m", "נ": "n", "ן": "n", "ס": "s", "ע": "a", "פ": "p", "ף": "f",
    "צ": "ts", "ץ": "ts", "ק": "k", "ר": "r", "ש": "sh", "ת": "t",
}

_GREEK = {
    "α": "a", "ά": "a", "β": "v", "γ": "g", "δ": "d", "ε": "e", "έ": "e",
    "ζ": "z", "η": "i", "ή": "i", "θ": "th", "ι": "i", "ί": "i", "ϊ": "i",
    "ΐ": "i", "κ": "k", "λ": "l", "μ": "m", "ν": "n", "ξ": "x", "ο": "o",
    "ό": "o", "π": "p", "ρ": "r", "σ": "s", "ς": "s", "τ": "t", "υ": "y",
    "ύ": "y", "ϋ": "y", "ΰ": "y", "φ": "f", "χ": "ch", "ψ": "ps", "ω": "o",
    "ώ": "o",
}

_DEVANAGARI = {
    "अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo",
    "ऋ": "ri", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au", "अं": "an",
    "क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "ng",
    "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "ny",
    "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n",
    "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
    "प": "p", "फ": "ph", "ब": "b", "भ": "bh", "म": "m",
    "य": "y", "र": "r", "ल": "l", "व": "v", "श": "sh", "ष": "sh",
    "स": "s", "ह": "h", "ा": "a", "ि": "i", "ी": "ee", "ु": "u",
    "ू": "oo", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au",
    "ं": "n", "ः": "h", "्": "", "ँ": "n", "़": "", "ॉ": "o",
}

_THAI = {
    "ก": "k", "ข": "kh", "ฃ": "kh", "ค": "kh", "ฅ": "kh", "ฆ": "kh", "ง": "ng",
    "จ": "ch", "ฉ": "ch", "ช": "ch", "ซ": "s", "ฌ": "ch", "ญ": "y", "ฎ": "d",
    "ฏ": "t", "ฐ": "th", "ฑ": "th", "ฒ": "th", "ณ": "n", "ด": "d", "ต": "t",
    "ถ": "th", "ท": "th", "ธ": "th", "น": "n", "บ": "b", "ป": "p", "ผ": "ph",
    "ฝ": "f", "พ": "ph", "ฟ": "f", "ภ": "ph", "ม": "m", "ย": "y", "ร": "r",
    "ล": "l", "ว": "w", "ศ": "s", "ษ": "s", "ส": "s", "ห": "h", "ฬ": "l",
    "อ": "o", "ฮ": "h",
    "ะ": "a", "ั": "a", "า": "a", "ำ": "am", "ิ": "i", "ี": "i", "ึ": "ue",
    "ื": "ue", "ุ": "u", "ู": "u", "เ": "e", "แ": "ae", "โ": "o", "ใ": "ai",
    "ไ": "ai", "็": "", "่": "", "้": "", "๊": "", "๋": "", "์": "", "ๆ": "",
}

_HANGUL_INITIALS = [
    "g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s", "ss", "", "j", "jj",
    "ch", "k", "t", "p", "h",
]
_HANGUL_MEDIALS = [
    "a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae", "oe",
    "yo", "u", "wo", "we", "wi", "yu", "eu", "ui", "i",
]
_HANGUL_FINALS = [
    "", "k", "k", "k", "n", "n", "n", "t", "l", "l", "l", "l", "l", "l", "l",
    "l", "m", "p", "p", "t", "t", "ng", "t", "t", "k", "t", "p", "t",
]


def _slug_latin(text: str) -> str:
    s = (
        text.replace("ß", "ss")
        .replace("œ", "oe")
        .replace("æ", "ae")
        .replace("ł", "l")
        .replace("Ł", "l")
        .replace("đ", "d")
        .replace("Đ", "d")
        .replace("ı", "i")
        .replace("İ", "i")
        .replace("ø", "o")
        .replace("Ø", "o")
    )
    s = unicodedata.normalize("NFD", s)
    s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    s = s.lower()
    s = re.sub(r"[^a-z0-9]", "", s)
    return s


def _slug_japanese(reading: str | None, rank: int) -> str:
    if not isinstance(reading, str) or not reading:
        return str(rank)
    hira = "".join(
        chr(ord(c) - 96) if 12449 <= ord(c) <= 12534 else c for c in reading
    )
    out = []
    sokuon = False
    i = 0
    while i < len(hira):
        ch = hira[i]
        if ch == "っ":
            sokuon = True
            i += 1
            continue
        if ch in ("ー", "・", "〜", "　", " "):
            i += 1
            continue
        if i + 1 < len(hira) and hira[i : i + 2] in _HIRAGANA_2:
            rom = _HIRAGANA_2[hira[i : i + 2]]
            i += 2
        elif ch in _HIRAGANA_1:
            rom = _HIRAGANA_1[ch]
            i += 1
        else:
            rom = ch
            i += 1
        if sokuon and rom:
            rom = rom[0] + rom
            sokuon = False
        out.append(rom)
    res = re.sub(r"[^a-z0-9]", "", "".join(out).lower())
    return res if res else str(rank)


def _slug_korean(word: str | None, rank: int) -> str:
    if not isinstance(word, str) or not word:
        return str(rank)
    out = []
    for ch in word:
        cp = ord(ch)
        if 0xAC00 <= cp <= 0xD7A3:
            idx = cp - 0xAC00
            ini = idx // (21 * 28)
            med = (idx % (21 * 28)) // 28
            fin = idx % 28
            out.append(_HANGUL_INITIALS[ini] + _HANGUL_MEDIALS[med] + _HANGUL_FINALS[fin])
        else:
            out.append(ch)
    res = re.sub(r"[^a-z0-9]", "", "".join(out).lower())
    return res if res else str(rank)


def _slug_map(text: str | None, rank: int, mapping: dict[str, str], strip_mn: bool = False) -> str:
    if not isinstance(text, str) or not text:
        return str(rank)
    s = text.lower()
    if strip_mn:
        s = unicodedata.normalize("NFD", s)
        s = "".join(ch for ch in s if unicodedata.category(ch) != "Mn")
    out = "".join(mapping.get(ch, ch) for ch in s)
    res = re.sub(r"[^a-z0-9]", "", out.lower())
    return res if res else str(rank)


def _slug_mandarin(pinyin: str | None, rank: int) -> str:
    if not isinstance(pinyin, str) or not pinyin:
        return str(rank)
    s = pinyin.replace("ü", "v").replace("Ü", "v")
    res = _slug_latin(s)
    return res if res else str(rank)


def slugify_word(language: str, word: str, rank: int, extra: dict) -> str:
    if language == "japanese":
        return _slug_japanese(extra.get("reading"), rank)
    if language == "russian":
        return _slug_map(word, rank, _CYRILLIC_RU)
    if language == "korean":
        return _slug_korean(word, rank)
    if language == "arabic":
        return _slug_map(word, rank, _ARABIC)
    if language == "mandarin":
        return _slug_mandarin(extra.get("pinyin"), rank)
    if language == "hindi":
        return _slug_map(word, rank, _DEVANAGARI)
    if language == "hebrew":
        return _slug_map(word, rank, _HEBREW, strip_mn=True)
    if language == "greek":
        return _slug_map(word, rank, _GREEK)
    if language == "ukrainian":
        return _slug_map(word, rank, _CYRILLIC_UK)
    if language == "thai":
        return _slug_map(word, rank, _THAI)
    if language == "bulgarian":
        return _slug_map(word, rank, _CYRILLIC_BG)
    if language == "urdu":
        return _slug_map(word, rank, _URDU)
    res = _slug_latin(word)
    return res if res else str(rank)


# ---------------------------------------------------------------------------
# SQLite & Downloader
# ---------------------------------------------------------------------------


def init_audio_table(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS audio_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            word_id INTEGER NOT NULL,
            language_slug TEXT NOT NULL,
            rank INTEGER NOT NULL,
            voice_id TEXT NOT NULL,
            url TEXT NOT NULL,
            local_path TEXT NOT NULL,
            status TEXT NOT NULL,
            http_status INTEGER,
            file_size INTEGER,
            attempts INTEGER NOT NULL DEFAULT 0,
            last_error TEXT,
            downloaded_at TEXT,
            FOREIGN KEY (word_id) REFERENCES words(id) ON DELETE CASCADE,
            UNIQUE (word_id, voice_id)
        );
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_audio_status ON audio_files(status);"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_audio_lang_rank ON audio_files(language_slug, rank);"
    )
    conn.commit()


def setup_logging(log_path: Path) -> logging.Logger:
    logger = logging.getLogger("audio_downloader")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()

    fmt = logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(sh)
    return logger


def download_with_backoff(
    url: str,
    dest: Path,
    logger: logging.Logger,
    max_retries: int = 5,
    base_backoff: float = 2.0,
) -> tuple[str, int | None, int | None, int, str | None]:
    """Download url to dest with exponential backoff on 429/5xx.

    Returns (status, http_status, file_size, attempts, last_error).
    """
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "audio/mpeg,audio/*;q=0.9,*/*;q=0.8",
    }
    req = urllib.request.Request(url, headers=headers)

    for attempt in range(1, max_retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                return ("downloaded", resp.status, len(data), attempt, None)
        except urllib.error.HTTPError as exc:
            code = exc.code
            if code == 404:
                return ("not_found", code, None, attempt, f"HTTP {code}")
            if code == 429 or 500 <= code < 600:
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                wait = float(retry_after) if retry_after and retry_after.isdigit() else base_backoff * (2 ** (attempt - 1))
                logger.warning(
                    "HTTP %s for %s (attempt %d/%d) — backing off %.1fs",
                    code, url, attempt, max_retries, wait,
                )
                if attempt < max_retries:
                    time.sleep(wait)
                    continue
                return ("failed", code, None, attempt, f"HTTP {code} after {attempt} attempts")
            return ("failed", code, None, attempt, f"HTTP {code}")
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            wait = base_backoff * (2 ** (attempt - 1))
            logger.warning(
                "Network error for %s (attempt %d/%d): %s — backing off %.1fs",
                url, attempt, max_retries, exc, wait,
            )
            if attempt < max_retries:
                time.sleep(wait)
                continue
            return ("failed", None, None, attempt, str(exc))

    return ("failed", None, None, max_retries, "Exhausted retries")


def main() -> int:
    parser = argparse.ArgumentParser(description="Download word audio files.")
    parser.add_argument("--delay", type=float, default=0.15, help="Delay between requests in seconds (default: 0.15)")
    parser.add_argument("--all-voices", action="store_true", help="Download all voices instead of primary voice only")
    parser.add_argument("--test-first", action="store_true", help="Only download rank=1 of each language to verify URLs")
    parser.add_argument("--language", type=str, default=None, help="Filter to a single language slug")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent
    db_path = root / "words.db"
    audio_dir = root / "audio"
    log_path = root / "download_audio.log"

    logger = setup_logging(log_path)
    conn = sqlite3.connect(db_path)
    init_audio_table(conn)

    lang_query = "SELECT slug, audio_base_url, voices_json FROM languages"
    lang_params: tuple = ()
    if args.language:
        lang_query += " WHERE slug = ?"
        lang_params = (args.language,)
    lang_query += " ORDER BY slug"

    languages = conn.execute(lang_query, lang_params).fetchall()
    if not languages:
        logger.error("No languages found in %s", db_path)
        return 1

    # Load already-downloaded set for fast resume
    existing = {
        (row[0], row[1]): row[2]
        for row in conn.execute(
            "SELECT word_id, voice_id, local_path FROM audio_files WHERE status = 'downloaded'"
        )
    }

    total_downloaded = 0
    total_skipped = 0
    total_failed = 0
    total_not_found = 0

    for lang_slug, audio_base_url, voices_json in languages:
        voices = json.loads(voices_json)
        target_voices = voices if args.all_voices else voices[:1]

        word_query = "SELECT id, rank, word, extra_json FROM words WHERE language_slug = ?"
        if args.test_first:
            word_query += " AND rank = 1"
        word_query += " ORDER BY rank"

        words = conn.execute(word_query, (lang_slug,)).fetchall()
        logger.info("Starting %s (%d words, %d voice(s))", lang_slug, len(words), len(target_voices))

        for word_id, rank, word, extra_json in words:
            extra = json.loads(extra_json) if extra_json else {}
            word_slug = slugify_word(lang_slug, word, rank, extra)
            filename = f"{rank:04d}-{word_slug}.mp3"

            for v in target_voices:
                voice_id = v["id"]
                local_path = audio_dir / lang_slug / voice_id / filename

                if (word_id, voice_id) in existing and Path(existing[(word_id, voice_id)]).exists() and Path(existing[(word_id, voice_id)]).stat().st_size > 0:
                    total_skipped += 1
                    continue

                url = f"{audio_base_url}/tts/frequency/{lang_slug}/{voice_id}/{filename}"
                status, http_status, file_size, attempts, last_error = download_with_backoff(
                    url, local_path, logger
                )
                now = datetime.now(timezone.utc).isoformat()

                conn.execute(
                    """
                    INSERT INTO audio_files (
                        word_id, language_slug, rank, voice_id, url, local_path,
                        status, http_status, file_size, attempts, last_error, downloaded_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(word_id, voice_id) DO UPDATE SET
                        url=excluded.url,
                        local_path=excluded.local_path,
                        status=excluded.status,
                        http_status=excluded.http_status,
                        file_size=excluded.file_size,
                        attempts=excluded.attempts,
                        last_error=excluded.last_error,
                        downloaded_at=excluded.downloaded_at;
                    """,
                    (
                        word_id, lang_slug, rank, voice_id, url, str(local_path),
                        status, http_status, file_size, attempts, last_error,
                        now if status == "downloaded" else None,
                    ),
                )

                if status == "downloaded":
                    total_downloaded += 1
                elif status == "not_found":
                    total_not_found += 1
                    logger.warning("404 Not Found: %s (%s #%d '%s')", url, lang_slug, rank, word)
                else:
                    total_failed += 1
                    logger.error("Failed: %s (%s)", url, last_error)

                if (total_downloaded + total_not_found + total_failed) % 100 == 0:
                    conn.commit()
                    logger.info(
                        "Progress: downloaded=%d skipped=%d not_found=%d failed=%d",
                        total_downloaded, total_skipped, total_not_found, total_failed,
                    )

                time.sleep(args.delay)

        conn.commit()

    conn.close()
    logger.info(
        "Finished! downloaded=%d skipped=%d not_found=%d failed=%d",
        total_downloaded, total_skipped, total_not_found, total_failed,
    )
    return 0 if total_failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
