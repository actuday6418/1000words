#!/usr/bin/env python3
"""Expand packs/turkish.zip by preserving existing ranks 1-1000 (with audio)
and appending new unique Turkish lemmas from kaikki_tr_10k.json.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACK_PATH = ROOT / "packs" / "turkish.zip"
KAIKKI_JSON = ROOT / "kaikki_tr_10k.json"


def tr_lower(s: str) -> str:
    return s.replace("İ", "i").replace("I", "ı").lower()


def main() -> None:
    if not PACK_PATH.exists():
        raise SystemExit(f"Missing {PACK_PATH}")
    if not KAIKKI_JSON.exists():
        raise SystemExit(f"Missing {KAIKKI_JSON}")

    kaikki_words = json.loads(KAIKKI_JSON.read_text(encoding="utf-8"))

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        old_db = tmp / "old_pack.db"
        new_db = tmp / "new_pack.db"
        audio_files: list[tuple[str, bytes]] = []

        with zipfile.ZipFile(PACK_PATH, "r") as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            old_db.write_bytes(zf.read("pack.db"))
            for info in zf.infolist():
                if info.filename.startswith("audio/") and info.filename.endswith(".mp3"):
                    audio_files.append((info.filename, zf.read(info.filename)))

        conn = sqlite3.connect(old_db)
        try:
            existing_rows = conn.execute(
                "SELECT idx, rank, word, translation, pos, cefr, reading, audio, sentences_json "
                "FROM words ORDER BY rank ASC"
            ).fetchall()
        finally:
            conn.close()

        seen = {tr_lower(r[2]) for r in existing_rows}
        next_idx = len(existing_rows)
        next_rank = max((r[1] for r in existing_rows), default=0) + 1

        new_rows = list(existing_rows)
        added = 0
        for entry in kaikki_words:
            wl = tr_lower(entry["word"])
            if wl in seen:
                continue
            seen.add(wl)
            sentences = [{"text": ex["tr"], "en": ex["en"]} for ex in entry.get("examples", [])]
            new_rows.append((
                next_idx,
                next_rank,
                entry["word"],
                entry.get("translation", ""),
                entry.get("pos", ""),
                "",
                None,
                None,
                json.dumps(sentences, ensure_ascii=False),
            ))
            next_idx += 1
            next_rank += 1
            added += 1

        manifest["word_count"] = len(new_rows)
        manifest["version"] = int(manifest.get("version", 2)) + 1

        pconn = sqlite3.connect(new_db)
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
                new_rows,
            )
            pconn.commit()
        finally:
            pconn.close()

        with zipfile.ZipFile(PACK_PATH, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            zf.write(new_db, arcname="pack.db")
            for arc_name, data in audio_files:
                zf.writestr(arc_name, data)

    size_mb = PACK_PATH.stat().st_size / (1024 * 1024)
    print(
        f"Updated {PACK_PATH}: preserved {len(existing_rows)} existing words "
        f"+ added {added} Kaikki words = {len(new_rows)} total "
        f"({len(audio_files)} audio files, {size_mb:.2f} MB)"
    )


if __name__ == "__main__":
    main()
