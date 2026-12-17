#!/usr/bin/env python3
"""Export compact language packs (<lang>.zip) from words.db and audio/."""

import argparse
import json
import os
import sqlite3
import tempfile
import zipfile
from pathlib import Path

DB_PATH = Path("words.db")
OUT_DIR = Path("packs")


def export_language(conn: sqlite3.Connection, lang_slug: str, out_dir: Path, max_sentences: int = 3) -> Path:
    cur = conn.cursor()
    lang_row = cur.execute(
        "SELECT slug, name, flag, locale_code, word_count FROM languages WHERE slug = ?",
        (lang_slug,),
    ).fetchone()
    if not lang_row:
        raise ValueError(f"Language not found: {lang_slug}")

    slug, name, flag, locale_code, word_count = lang_row

    words_rows = cur.execute(
        """
        SELECT id, rank, word, translation, pos, cefr, extra_json
        FROM words
        WHERE language_slug = ?
        ORDER BY rank ASC
        """,
        (lang_slug,),
    ).fetchall()

    # Map word_id -> local_path for downloaded audio
    audio_map = {}
    for word_id, local_path in cur.execute(
        """
        SELECT word_id, local_path
        FROM audio_files
        WHERE language_slug = ? AND status = 'downloaded'
        """,
        (lang_slug,),
    ):
        if word_id not in audio_map and local_path and os.path.exists(local_path):
            audio_map[word_id] = local_path

    words_data = []
    audio_to_pack = []

    for word_id, rank, word, translation, pos, cefr, extra_json in words_rows:
        extra = json.loads(extra_json) if extra_json else {}
        sentences = cur.execute(
            """
            SELECT ts.sentence_text, ts.english_text
            FROM word_sentences ws
            JOIN tatoeba_sentences ts ON ts.sentence_id = ws.sentence_id
            WHERE ws.word_id = ?
            ORDER BY ws.untaught_count ASC, ws.max_rank ASC, ws.is_original DESC, ws.sentence_len ASC
            LIMIT ?
            """,
            (word_id, max_sentences),
        ).fetchall()

        audio_rel = None
        if word_id in audio_map:
            audio_rel = f"audio/{rank}.mp3"
            audio_to_pack.append((audio_map[word_id], audio_rel))

        reading = (
            extra.get("reading")
            or extra.get("pinyin")
            or extra.get("romanization")
            or None
        )
        words_data.append(
            (
                len(words_data),
                rank,
                word,
                translation or "",
                pos or "",
                cefr or "",
                reading,
                audio_rel,
                json.dumps(
                    [{"text": s_text, "en": e_text or ""} for s_text, e_text in sentences],
                    ensure_ascii=False,
                ),
            )
        )

    manifest = {
        "slug": slug,
        "name": name or slug.capitalize(),
        "flag": flag or "",
        "locale_code": locale_code or "",
        "word_count": len(words_data),
        "version": 2,
    }

    out_dir.mkdir(parents=True, exist_ok=True)
    zip_path = out_dir / f"{slug}.zip"
    with tempfile.TemporaryDirectory() as tmpdir:
        pack_db_path = Path(tmpdir) / "pack.db"
        pconn = sqlite3.connect(pack_db_path)
        try:
            pconn.execute(
                """
                CREATE TABLE words (
                    idx INTEGER PRIMARY KEY,
                    rank INTEGER NOT NULL,
                    word TEXT NOT NULL,
                    translation TEXT NOT NULL,
                    pos TEXT NOT NULL,
                    cefr TEXT NOT NULL,
                    reading TEXT,
                    audio TEXT,
                    sentences_json TEXT NOT NULL
                )
                """
            )
            pconn.executemany(
                "INSERT INTO words VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                words_data,
            )
            pconn.commit()
        finally:
            pconn.close()

        with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            zf.write(pack_db_path, arcname="pack.db")
            for src_path, arc_name in audio_to_pack:
                zf.write(src_path, arcname=arc_name)

    size_mb = zip_path.stat().st_size / (1024 * 1024)
    print(f"Exported {zip_path} ({len(words_data)} words, {len(audio_to_pack)} audio files, {size_mb:.2f} MB)")
    return zip_path


def main():
    parser = argparse.ArgumentParser(description="Export language packs from words.db")
    parser.add_argument("languages", nargs="*", help="Language slugs to export (default: all)")
    parser.add_argument("--out", default=str(OUT_DIR), help="Output directory")
    args = parser.parse_args()

    conn = sqlite3.connect(DB_PATH)
    try:
        langs = args.languages
        if not langs:
            langs = [r[0] for r in conn.execute("SELECT slug FROM languages ORDER BY slug").fetchall()]
        for lang in langs:
            export_language(conn, lang, Path(args.out))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
