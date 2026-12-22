#!/usr/bin/env python3
"""Generate Piper TTS audio (Opus .ogg, 16kHz mono 20kbps) for language packs
and record provenance using a normalized audio_source table + audio_source_id FK.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import subprocess
import tempfile
import urllib.request
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKS_DIR = ROOT / "packs"
MODELS_DIR = ROOT / "models" / "piper"
VOICES_JSON_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main/voices.json"
HF_BASE_URL = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
USER_AGENT = "1000words-piper-audio/1.0"

# All 30 supported languages (Croatian / hr excluded: not in Piper)
SLUG_TO_PIPER_LANG: dict[str, str] = {
    "arabic": "ar",
    "bulgarian": "bg",
    "czech": "cs",
    "danish": "da",
    "dutch": "nl",
    "estonian": "et",
    "finnish": "fi",
    "greek": "el",
    "hebrew": "he",
    "hindi": "hi",
    "hungarian": "hu",
    "indonesian": "id",
    "italian": "it",
    "japanese": "ja",
    "korean": "ko",
    "mandarin": "zh",
    "norwegian": "no",
    "polish": "pl",
    "portuguese": "pt",
    "romanian": "ro",
    "russian": "ru",
    "serbian": "sr",
    "slovak": "sk",
    "slovenian": "sl",
    "swedish": "sv",
    "thai": "th",
    "turkish": "tr",
    "ukrainian": "uk",
    "urdu": "ur",
    "vietnamese": "vi",
}

QUALITY_RANK = {"medium": 0, "high": 1, "low": 2, "x_low": 3}


def download_file(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        dest.write_bytes(resp.read())


def load_voices_catalog() -> dict:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    cache = MODELS_DIR / "voices.json"
    if not cache.exists():
        print("Fetching Piper voices.json...")
        download_file(VOICES_JSON_URL, cache)
    return json.loads(cache.read_text(encoding="utf-8"))


def pick_voice(voices: dict, lang_code: str) -> tuple[str, dict] | None:
    candidates = [
        (key, meta)
        for key, meta in voices.items()
        if key.startswith(f"{lang_code}_")
    ]
    if not candidates:
        return None
    candidates.sort(
        key=lambda kv: (
            QUALITY_RANK.get(kv[1].get("quality", "low"), 9),
            0 if kv[1].get("num_speakers", 1) == 1 else 1,
            kv[0],
        )
    )
    return candidates[0]


def ensure_model(voice_key: str, meta: dict) -> Path:
    files = meta.get("files", {})
    onnx_rel = next((k for k in files if k.endswith(".onnx")), None)
    cfg_rel = next((k for k in files if k.endswith(".onnx.json")), None)
    if not onnx_rel or not cfg_rel:
        raise RuntimeError(f"Missing file metadata for voice {voice_key}")

    onnx_path = MODELS_DIR / Path(onnx_rel).name
    cfg_path = MODELS_DIR / Path(cfg_rel).name
    if not onnx_path.exists():
        print(f"  Downloading {onnx_path.name}...")
        download_file(f"{HF_BASE_URL}/{onnx_rel}", onnx_path)
    if not cfg_path.exists():
        download_file(f"{HF_BASE_URL}/{cfg_rel}", cfg_path)
    return onnx_path


def synth_one_fallback(rank: int, word: str, model_path: Path, wav_path: Path, ogg_path: Path) -> tuple[int, str, bytes] | None:
    p = subprocess.run(
        ["piper", "-m", str(model_path), "-f", str(wav_path)],
        input=word.replace("\n", " ").strip() or " ",
        text=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if p.returncode != 0 or not wav_path.exists() or wav_path.stat().st_size < 44:
        wav_path.unlink(missing_ok=True)
        return None
    return wav_to_ogg(rank, wav_path, ogg_path)


def wav_to_ogg(rank: int, wav_path: Path, ogg_path: Path) -> tuple[int, str, bytes]:
    subprocess.run(
        [
            "ffmpeg", "-y", "-i", str(wav_path),
            "-c:a", "libopus", "-b:a", "20k", "-ac", "1", "-ar", "16000",
            "-application", "voip",
            str(ogg_path),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    data = ogg_path.read_bytes()
    wav_path.unlink(missing_ok=True)
    ogg_path.unlink(missing_ok=True)
    return rank, f"audio/{rank}.ogg", data


def process_language(slug: str, voices: dict, workers: int = 4) -> None:
    lang_code = SLUG_TO_PIPER_LANG.get(slug)
    if not lang_code:
        print(f"[{slug}] Skipping (not mapped to Piper)")
        return
    pack_path = PACKS_DIR / f"{slug}.zip"
    if not pack_path.exists():
        print(f"[{slug}] Missing {pack_path}, skipping")
        return

    picked = pick_voice(voices, lang_code)
    if not picked:
        print(f"[{slug}] No Piper voice found for '{lang_code}', skipping")
        return
    voice_key, meta = picked
    print(f"[{slug}] Using Piper voice: {voice_key} (quality={meta.get('quality')})")
    model_path = ensure_model(voice_key, meta)
    source_name = f"piper:{voice_key}"

    with tempfile.TemporaryDirectory() as tmp:
        tmpdir = Path(tmp)
        old_db = tmpdir / "old_pack.db"
        new_db = tmpdir / "new_pack.db"

        with zipfile.ZipFile(pack_path, "r") as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            old_db.write_bytes(zf.read("pack.db"))

        conn = sqlite3.connect(old_db)
        try:
            rows = conn.execute(
                "SELECT idx, rank, word, translation, pos, cefr, reading, sentences_json "
                "FROM words ORDER BY rank ASC"
            ).fetchall()
        finally:
            conn.close()

        wav_dir = tmpdir / "wavs"
        ogg_dir = tmpdir / "oggs"
        wav_dir.mkdir()
        ogg_dir.mkdir()
        lines_input = "\n".join(word.replace("\n", " ").strip() or " " for _, _, word, *_ in rows) + "\n"
        print(f"  Synthesizing {len(rows)} words (single Piper batch)...")
        batch_proc = subprocess.run(
            ["piper", "-m", str(model_path), "-d", str(wav_dir), "--output-dir-naming", "timestamp"],
            input=lines_input,
            text=True,
            capture_output=True,
        )
        wav_files = sorted(wav_dir.glob("*.wav"), key=lambda p: p.stat().st_mtime_ns)
        audio_blobs: list[tuple[str, bytes]] = []
        audio_map: dict[int, str] = {}
        skipped: list[tuple[int, str]] = []

        if batch_proc.returncode == 0 and len(wav_files) == len(rows):
            print(f"  Encoding {len(rows)} WAVs to Opus .ogg with {workers} workers...")
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futures = [
                    ex.submit(wav_to_ogg, rank, wav_path, ogg_dir / f"{rank}.ogg")
                    for (_, rank, *_), wav_path in zip(rows, wav_files)
                ]
                done = 0
                for fut in as_completed(futures):
                    rank, rel_path, data = fut.result()
                    audio_map[rank] = rel_path
                    audio_blobs.append((rel_path, data))
                    done += 1
                    if done % 1000 == 0 or done == len(rows):
                        print(f"    {done}/{len(rows)}")
        else:
            err_tail = (batch_proc.stderr or "").strip().splitlines()
            if any("ModuleNotFoundError" in line for line in err_tail):
                mod_line = next(line for line in err_tail if "ModuleNotFoundError" in line)
                raise RuntimeError(f"Missing Piper dependency: {mod_line}")
            print(f"  Batch mode failed (rc={batch_proc.returncode}, wavs={len(wav_files)}/{len(rows)}); falling back to per-word mode...")
            with ThreadPoolExecutor(max_workers=workers) as ex:
                futures = {
                    ex.submit(synth_one_fallback, rank, word, model_path, wav_dir / f"{rank}.wav", ogg_dir / f"{rank}.ogg"): (rank, word)
                    for _, rank, word, *_ in rows
                }
                done = 0
                for fut in as_completed(futures):
                    rank, word = futures[fut]
                    res = fut.result()
                    if res is None:
                        skipped.append((rank, word))
                    else:
                        r, rel_path, data = res
                        audio_map[r] = rel_path
                        audio_blobs.append((rel_path, data))
                    done += 1
                    if done % 500 == 0 or done == len(rows):
                        print(f"    {done}/{len(rows)} (ok={len(audio_blobs)}, skipped={len(skipped)})")
            if skipped:
                print(f"  Skipped {len(skipped)} words with empty Piper output: {sorted(skipped)[:10]}")

        # Write updated pack.db with normalized audio_source table
        pconn = sqlite3.connect(new_db)
        try:
            pconn.execute(
                """
                CREATE TABLE audio_source (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    is_tts INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            pconn.execute(
                "INSERT INTO audio_source (id, name, is_tts) VALUES (1, ?, 1)",
                (source_name,),
            )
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
                    audio_source_id INTEGER REFERENCES audio_source(id),
                    sentences_json TEXT NOT NULL
                )
                """
            )
            new_rows = [
                (idx, rank, word, trans, pos, cefr, reading, audio_map.get(rank), 1 if rank in audio_map else None, sjson)
                for idx, rank, word, trans, pos, cefr, reading, sjson in rows
            ]
            pconn.executemany(
                "INSERT INTO words VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                new_rows,
            )
            pconn.commit()
        finally:
            pconn.close()

        manifest["version"] = int(manifest.get("version", 2)) + 1
        with zipfile.ZipFile(pack_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            zf.write(new_db, arcname="pack.db")
            for arc_name, data in sorted(audio_blobs, key=lambda x: x[0]):
                zf.writestr(arc_name, data)

    size_mb = pack_path.stat().st_size / (1024 * 1024)
    print(f"  Done: {pack_path} ({len(rows)} words, {len(audio_blobs)} ogg files, {size_mb:.2f} MB)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Piper Opus audio for language packs")
    parser.add_argument("languages", nargs="*", help="Language slugs (default: all 30 except croatian)")
    parser.add_argument("--workers", type=int, default=4, help="Parallel worker threads")
    args = parser.parse_args()

    voices = load_voices_catalog()
    targets = args.languages if args.languages else sorted(SLUG_TO_PIPER_LANG.keys())
    for slug in targets:
        try:
            process_language(slug, voices, workers=args.workers)
        except Exception as exc:
            print(f"[{slug}] ERROR: {exc}")


if __name__ == "__main__":
    main()
