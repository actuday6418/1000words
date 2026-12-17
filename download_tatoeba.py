#!/usr/bin/env python3
"""Download Tatoeba per-language sentence exports, links, and base-sentence
metadata, then match example sentences (with English translations and
is_original flag) for every word in words.db.
"""

import bz2
import logging
import re
import sqlite3
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

LANG_TO_ISO3 = {
    "italian": "ita",
    "japanese": "jpn",
    "russian": "rus",
    "portuguese": "por",
    "dutch": "nld",
    "korean": "kor",
    "arabic": "ara",
    "mandarin": "cmn",
    "hindi": "hin",
    "turkish": "tur",
    "polish": "pol",
    "vietnamese": "vie",
    "hebrew": "heb",
    "greek": "ell",
    "ukrainian": "ukr",
    "swedish": "swe",
    "indonesian": "ind",
    "romanian": "ron",
    "finnish": "fin",
    "hungarian": "hun",
    "czech": "ces",
    "slovak": "slk",
    "slovenian": "slv",
    "estonian": "est",
    "croatian": "hrv",
    "norwegian": "nob",
    "danish": "dan",
    "serbian": "srp",
    "bulgarian": "bul",
    "urdu": "urd",
    "thai": "tha",
}

PER_LANG_URL = "https://downloads.tatoeba.org/exports/per_language/{iso3}/{iso3}_sentences.tsv.bz2"
LINKS_URL = "https://downloads.tatoeba.org/exports/links.tar.bz2"
BASE_URL = "https://downloads.tatoeba.org/exports/sentences_base.tar.bz2"


def setup_logging(log_path: Path) -> logging.Logger:
    logger = logging.getLogger("tatoeba")
    logger.setLevel(logging.INFO)
    logger.handlers.clear()
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s", "%Y-%m-%d %H:%M:%S")
    fh = logging.FileHandler(log_path, encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger


def download_file(url: str, dest: Path, logger: logging.Logger, retries: int = 4) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        logger.info("Cached: %s", dest.name)
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for attempt in range(1, retries + 1):
        try:
            logger.info("Downloading %s ...", url)
            with urllib.request.urlopen(req, timeout=120) as resp:
                tmp = dest.with_suffix(dest.suffix + ".tmp")
                with open(tmp, "wb") as f:
                    while True:
                        chunk = resp.read(1024 * 256)
                        if not chunk:
                            break
                        f.write(chunk)
                tmp.replace(dest)
            logger.info("Saved %s (%.1f MB)", dest.name, dest.stat().st_size / (1024 * 1024))
            return
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            wait = 2 ** attempt
            logger.warning("Attempt %d/%d failed for %s: %s (retrying in %ds)", attempt, retries, url, exc, wait)
            if attempt < retries:
                time.sleep(wait)
            else:
                raise


def init_tatoeba_tables(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS word_sentences (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            word_id INTEGER NOT NULL,
            language_slug TEXT NOT NULL,
            iso3 TEXT NOT NULL,
            sentence_id INTEGER NOT NULL,
            sentence_text TEXT NOT NULL,
            english_id INTEGER,
            english_text TEXT,
            is_original INTEGER,
            FOREIGN KEY (word_id) REFERENCES words(id) ON DELETE CASCADE,
            UNIQUE (word_id, sentence_id)
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ws_word ON word_sentences(word_id);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_ws_lang ON word_sentences(language_slug);")
    conn.commit()


def main() -> int:
    root = Path(__file__).resolve().parent
    tatoeba_dir = root / "tatoeba"
    tatoeba_dir.mkdir(parents=True, exist_ok=True)
    logger = setup_logging(root / "download_tatoeba.log")

    # 1. Download all 31 language exports + English
    iso3_list = sorted(set(LANG_TO_ISO3.values()) | {"eng"})
    for iso3 in iso3_list:
        url = PER_LANG_URL.format(iso3=iso3)
        download_file(url, tatoeba_dir / f"{iso3}_sentences.tsv.bz2", logger)
        time.sleep(0.2)

    # 2. Download links.tar.bz2 and sentences_base.tar.bz2
    download_file(LINKS_URL, tatoeba_dir / "links.tar.bz2", logger)
    download_file(BASE_URL, tatoeba_dir / "sentences_base.tar.bz2", logger)

    # 3. Load English sentences into memory: eng_id -> text
    logger.info("Loading English sentences...")
    eng_sentences: dict[int, str] = {}
    with bz2.open(tatoeba_dir / "eng_sentences.tsv.bz2", "rt", encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t", 2)
            if len(parts) == 3:
                eng_sentences[int(parts[0])] = parts[2]
    logger.info("Loaded %d English sentences", len(eng_sentences))

    # 4. Load links: sentence_id -> first eng_id
    logger.info("Loading links.tar.bz2 (filtering to English translations)...")
    src_to_eng: dict[int, int] = {}
    with tarfile.open(tatoeba_dir / "links.tar.bz2", "r:bz2") as tf:
        for member in tf:
            if member.isfile():
                f = tf.extractfile(member)
                assert f is not None
                for raw in f:
                    parts = raw.decode("utf-8").rstrip("\n").split("\t")
                    if len(parts) >= 2:
                        s_id = int(parts[0])
                        t_id = int(parts[1])
                        if t_id in eng_sentences and s_id not in src_to_eng:
                            src_to_eng[s_id] = t_id
    logger.info("Mapped %d sentences to English translations", len(src_to_eng))

    # 5. Load sentences_base.tar.bz2: sentence_id -> is_original (1 if base_id == 0 or \N)
    logger.info("Loading sentences_base.tar.bz2...")
    is_original_map: dict[int, int] = {}
    with tarfile.open(tatoeba_dir / "sentences_base.tar.bz2", "r:bz2") as tf:
        for member in tf:
            if member.isfile():
                f = tf.extractfile(member)
                assert f is not None
                for raw in f:
                    parts = raw.decode("utf-8").rstrip("\n").split("\t")
                    if len(parts) >= 2:
                        s_id = int(parts[0])
                        base_val = parts[1].strip()
                        is_original_map[s_id] = 1 if base_val in ("0", "\\N", "") else 0
    logger.info("Loaded %d base-sentence records", len(is_original_map))

    # 6. Match up to 5 example sentences per word in words.db
    conn = sqlite3.connect(root / "words.db")
    init_tatoeba_tables(conn)

    for lang_slug, iso3 in sorted(LANG_TO_ISO3.items()):
        words = conn.execute(
            "SELECT id, word FROM words WHERE language_slug = ? ORDER BY rank",
            (lang_slug,),
        ).fetchall()
        if not words:
            continue

        # Load sentences for this language that have an English translation
        lang_sents: list[tuple[int, str, int, str, int | None]] = []
        with bz2.open(tatoeba_dir / f"{iso3}_sentences.tsv.bz2", "rt", encoding="utf-8") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t", 2)
                if len(parts) == 3:
                    s_id = int(parts[0])
                    if s_id in src_to_eng:
                        eng_id = src_to_eng[s_id]
                        lang_sents.append(
                            (s_id, parts[2], eng_id, eng_sentences[eng_id], is_original_map.get(s_id))
                        )

        # Sort so original sentences come first, then shorter sentences
        lang_sents.sort(key=lambda x: (0 if x[4] == 1 else 1, len(x[1])))

        # Match words
        rows_to_insert = []
        no_space_lang = lang_slug in ("japanese", "mandarin", "thai")
        for word_id, word in words:
            w_lower = word.lower()
            matched = 0
            if no_space_lang:
                for s_id, s_text, eng_id, eng_text, is_orig in lang_sents:
                    if word in s_text:
                        rows_to_insert.append((word_id, lang_slug, iso3, s_id, s_text, eng_id, eng_text, is_orig))
                        matched += 1
                        if matched >= 5:
                            break
            else:
                pat = re.compile(r"(?<!\w)" + re.escape(w_lower) + r"(?!\w)", re.UNICODE)
                for s_id, s_text, eng_id, eng_text, is_orig in lang_sents:
                    if pat.search(s_text.lower()):
                        rows_to_insert.append((word_id, lang_slug, iso3, s_id, s_text, eng_id, eng_text, is_orig))
                        matched += 1
                        if matched >= 5:
                            break

        conn.execute("DELETE FROM word_sentences WHERE language_slug = ?", (lang_slug,))
        conn.executemany(
            """
            INSERT INTO word_sentences (
                word_id, language_slug, iso3, sentence_id, sentence_text,
                english_id, english_text, is_original
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            rows_to_insert,
        )
        conn.commit()
        logger.info("%s (%s): %d translated sentences, inserted %d word matches", lang_slug, iso3, len(lang_sents), len(rows_to_insert))

    conn.close()
    logger.info("All done!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
