#!/usr/bin/env python3
"""Store every translated Tatoeba sentence for the 31 languages in words.db
and build a prioritized word_sentences index:
  1. Fewer untaught words (words not yet taught / higher rank than target word)
  2. Lower max_rank (higher popularity words)
  3. Original sentences first (is_original DESC)
  4. Shortest sentence (sentence_len ASC)
"""

import bz2
import logging
import re
import sqlite3
import sys
import tarfile
from pathlib import Path

from download_tatoeba import LANG_TO_ISO3

TOKEN_RE = re.compile(r"\w+", re.UNICODE)


def setup_logging(log_path: Path) -> logging.Logger:
    logger = logging.getLogger("index_tatoeba")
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


def init_tables(conn: sqlite3.Connection) -> None:
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("DROP TABLE IF EXISTS word_sentences;")
    conn.execute("DROP TABLE IF EXISTS tatoeba_sentences;")

    conn.execute(
        """
        CREATE TABLE tatoeba_sentences (
            sentence_id INTEGER PRIMARY KEY,
            language_slug TEXT NOT NULL,
            iso3 TEXT NOT NULL,
            sentence_text TEXT NOT NULL,
            sentence_len INTEGER NOT NULL,
            english_id INTEGER,
            english_text TEXT,
            is_original INTEGER
        );
        """
    )
    conn.execute("CREATE INDEX idx_ts_lang ON tatoeba_sentences(language_slug);")

    conn.execute(
        """
        CREATE TABLE word_sentences (
            word_id INTEGER NOT NULL,
            language_slug TEXT NOT NULL,
            sentence_id INTEGER NOT NULL,
            untaught_count INTEGER NOT NULL,
            max_rank INTEGER NOT NULL,
            is_original INTEGER NOT NULL,
            sentence_len INTEGER NOT NULL,
            PRIMARY KEY (word_id, sentence_id),
            FOREIGN KEY (word_id) REFERENCES words(id) ON DELETE CASCADE,
            FOREIGN KEY (sentence_id) REFERENCES tatoeba_sentences(sentence_id) ON DELETE CASCADE
        );
        """
    )
    conn.execute(
        """
        CREATE INDEX idx_ws_priority
        ON word_sentences(word_id, untaught_count ASC, max_rank ASC, is_original DESC, sentence_len ASC);
        """
    )
    conn.commit()


def main() -> int:
    root = Path(__file__).resolve().parent
    tatoeba_dir = root / "tatoeba"
    logger = setup_logging(root / "index_tatoeba.log")

    logger.info("Loading English sentences...")
    eng_sentences: dict[int, str] = {}
    with bz2.open(tatoeba_dir / "eng_sentences.tsv.bz2", "rt", encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t", 2)
            if len(parts) == 3:
                eng_sentences[int(parts[0])] = parts[2]
    logger.info("Loaded %d English sentences", len(eng_sentences))

    logger.info("Loading links.tar.bz2...")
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
    logger.info("Mapped %d sentences to English", len(src_to_eng))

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

    conn = sqlite3.connect(root / "words.db")
    init_tables(conn)

    total_sentences = 0
    total_links = 0

    for lang_slug, iso3 in sorted(LANG_TO_ISO3.items()):
        words = conn.execute(
            "SELECT id, rank, word FROM words WHERE language_slug = ? ORDER BY rank",
            (lang_slug,),
        ).fetchall()
        if not words:
            continue

        # Map lowercase word -> (word_id, rank)
        word_map: dict[str, tuple[int, int]] = {}
        for wid, rank, w in words:
            wl = w.lower()
            if wl not in word_map:
                word_map[wl] = (wid, rank)

        no_space_lang = lang_slug in ("japanese", "mandarin", "thai")

        ts_rows = []
        ws_rows = []

        with bz2.open(tatoeba_dir / f"{iso3}_sentences.tsv.bz2", "rt", encoding="utf-8") as f:
            for line in f:
                parts = line.rstrip("\n").split("\t", 2)
                if len(parts) != 3:
                    continue
                s_id = int(parts[0])
                if s_id not in src_to_eng:
                    continue
                s_text = parts[2]
                s_len = len(s_text)
                eng_id = src_to_eng[s_id]
                eng_text = eng_sentences[eng_id]
                is_orig = 1 if is_original_map.get(s_id) == 1 else 0

                ts_rows.append((s_id, lang_slug, iso3, s_text, s_len, eng_id, eng_text, is_orig))

                if no_space_lang:
                    matched = [(wid, rank) for w_str, (wid, rank) in word_map.items() if w_str in s_text]
                    if matched:
                        max_r = max(r for _, r in matched)
                        for wid, target_rank in matched:
                            untaught = sum(1 for _, r in matched if r > target_rank)
                            ws_rows.append((wid, lang_slug, s_id, untaught, max_r, is_orig, s_len))
                else:
                    tokens = TOKEN_RE.findall(s_text.lower())
                    if not tokens:
                        continue
                    matched_ranks: dict[int, int] = {}
                    unknown_tokens = 0
                    for tok in tokens:
                        if tok in word_map:
                            wid, r = word_map[tok]
                            matched_ranks[wid] = r
                        else:
                            unknown_tokens += 1
                    if matched_ranks:
                        max_r = max(matched_ranks.values())
                        for wid, target_rank in matched_ranks.items():
                            untaught = unknown_tokens + sum(1 for r in matched_ranks.values() if r > target_rank)
                            ws_rows.append((wid, lang_slug, s_id, untaught, max_r, is_orig, s_len))

        conn.executemany(
            """
            INSERT OR IGNORE INTO tatoeba_sentences (
                sentence_id, language_slug, iso3, sentence_text, sentence_len,
                english_id, english_text, is_original
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
            """,
            ts_rows,
        )
        conn.executemany(
            """
            INSERT OR IGNORE INTO word_sentences (
                word_id, language_slug, sentence_id, untaught_count, max_rank, is_original, sentence_len
            ) VALUES (?, ?, ?, ?, ?, ?, ?);
            """,
            ws_rows,
        )
        conn.commit()
        total_sentences += len(ts_rows)
        total_links += len(ws_rows)
        logger.info("%s (%s): stored %d sentences, %d word-sentence links", lang_slug, iso3, len(ts_rows), len(ws_rows))

    conn.close()
    logger.info("Done! Total sentences=%d, total word-sentence links=%d", total_sentences, total_links)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
