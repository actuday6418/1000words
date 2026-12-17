#!/usr/bin/env python3
"""Scrape the 1000 most common words from lenguia.com for a list of languages.

Saves every fetched raw HTML page to ./raw/<slug>.html and stores all parsed
language metadata and word datapoints in ./words.db (SQLite).
"""

import json
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

BASE_URL = "https://www.lenguia.com/tools/most-common-words/{slug}"

LANGUAGES = [
    "italian",
    "japanese",
    "russian",
    "portuguese",
    "dutch",
    "korean",
    "arabic",
    "mandarin",
    "hindi",
    "turkish",
    "polish",
    "vietnamese",
    "hebrew",
    "greek",
    "ukrainian",
    "swedish",
    "indonesian",
    "romanian",
    "finnish",
    "hungarian",
    "czech",
    "slovak",
    "slovenian",
    "estonian",
    "croatian",
    "norwegian",
    "danish",
    "serbian",
    "bulgarian",
    "urdu",
    "thai",
]

NEXT_DATA_RE = re.compile(
    r'<script[^>]*id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>',
    re.DOTALL,
)

KNOWN_WORD_KEYS = {"rank", "word", "translation", "pos", "cefr"}


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS languages (
            slug TEXT PRIMARY KEY,
            name TEXT,
            lead_language TEXT,
            flag TEXT,
            locale_code TEXT,
            audio_base_url TEXT,
            has_podcasts INTEGER,
            show_deck_sentence INTEGER,
            voices_json TEXT,
            raw_file_path TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            word_count INTEGER NOT NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS words (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            language_slug TEXT NOT NULL,
            rank INTEGER NOT NULL,
            word TEXT NOT NULL,
            translation TEXT,
            pos TEXT,
            cefr TEXT,
            extra_json TEXT,
            FOREIGN KEY (language_slug) REFERENCES languages(slug) ON DELETE CASCADE,
            UNIQUE (language_slug, rank)
        );
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_words_lang_rank ON words(language_slug, rank);"
    )
    conn.commit()


def fetch_html(url: str, retries: int = 3, backoff: float = 2.0) -> str:
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    req = urllib.request.Request(url, headers=headers)
    last_err: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read().decode("utf-8")
        except (urllib.error.URLError, TimeoutError) as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(backoff * attempt)
    raise RuntimeError(f"Failed to fetch {url}: {last_err}")


def extract_page_props(html: str, slug: str) -> dict:
    match = NEXT_DATA_RE.search(html)
    if not match:
        raise ValueError(f"__NEXT_DATA__ not found in {slug}")
    data = json.loads(match.group(1))
    props = data.get("props", {}).get("pageProps")
    if not isinstance(props, dict) or "words" not in props:
        raise ValueError(f"Unexpected pageProps structure in {slug}")
    return props


def save_language(
    conn: sqlite3.Connection,
    slug: str,
    props: dict,
    raw_path: Path,
    fetched_at: str,
) -> int:
    words = props.get("words", [])
    conn.execute(
        """
        INSERT INTO languages (
            slug, name, lead_language, flag, locale_code, audio_base_url,
            has_podcasts, show_deck_sentence, voices_json, raw_file_path,
            fetched_at, word_count
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(slug) DO UPDATE SET
            name=excluded.name,
            lead_language=excluded.lead_language,
            flag=excluded.flag,
            locale_code=excluded.locale_code,
            audio_base_url=excluded.audio_base_url,
            has_podcasts=excluded.has_podcasts,
            show_deck_sentence=excluded.show_deck_sentence,
            voices_json=excluded.voices_json,
            raw_file_path=excluded.raw_file_path,
            fetched_at=excluded.fetched_at,
            word_count=excluded.word_count;
        """,
        (
            slug,
            props.get("name"),
            props.get("leadLanguage"),
            props.get("flag"),
            props.get("localeCode"),
            props.get("audioBaseUrl"),
            int(bool(props.get("hasPodcasts"))) if props.get("hasPodcasts") is not None else None,
            int(bool(props.get("showDeckSentence"))) if props.get("showDeckSentence") is not None else None,
            json.dumps(props.get("voices", []), ensure_ascii=False),
            str(raw_path),
            fetched_at,
            len(words),
        ),
    )

    conn.execute("DELETE FROM words WHERE language_slug = ?;", (slug,))
    rows = []
    for w in words:
        extra = {k: v for k, v in w.items() if k not in KNOWN_WORD_KEYS}
        rows.append(
            (
                slug,
                w.get("rank"),
                w.get("word"),
                w.get("translation"),
                w.get("pos"),
                w.get("cefr"),
                json.dumps(extra, ensure_ascii=False) if extra else None,
            )
        )
    conn.executemany(
        """
        INSERT INTO words (
            language_slug, rank, word, translation, pos, cefr, extra_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?);
        """,
        rows,
    )
    conn.commit()
    return len(rows)


def main() -> int:
    root = Path(__file__).resolve().parent
    raw_dir = root / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    db_path = root / "words.db"

    conn = sqlite3.connect(db_path)
    init_db(conn)

    failed = []
    for idx, slug in enumerate(LANGUAGES, start=1):
        raw_path = raw_dir / f"{slug}.html"
        url = BASE_URL.format(slug=slug)
        try:
            if raw_path.exists() and raw_path.stat().st_size > 0:
                html = raw_path.read_text(encoding="utf-8")
                source = "cached"
            else:
                html = fetch_html(url)
                raw_path.write_text(html, encoding="utf-8")
                source = "fetched"
                time.sleep(0.4)

            props = extract_page_props(html, slug)
            fetched_at = datetime.now(timezone.utc).isoformat()
            count = save_language(conn, slug, props, raw_path, fetched_at)
            print(f"[{idx}/{len(LANGUAGES)}] {slug}: {count} words ({source})")
        except Exception as exc:
            print(f"[{idx}/{len(LANGUAGES)}] {slug}: ERROR - {exc}", file=sys.stderr)
            failed.append((slug, str(exc)))

    conn.close()
    if failed:
        print(f"\nCompleted with {len(failed)} failure(s):", file=sys.stderr)
        for slug, err in failed:
            print(f"  - {slug}: {err}", file=sys.stderr)
        return 1
    print(f"\nDone! All {len(LANGUAGES)} languages saved to {db_path} and {raw_dir}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
