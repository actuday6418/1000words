#!/usr/bin/env python3
"""Download Kaikki JSONL dictionaries, filter to clean lemmas, rank by Tatoeba
frequency with English-linked example sentences, and expand packs/<lang>.zip
(preserving existing ranks 1-1000 and any existing audio files).
"""

from __future__ import annotations

import argparse
import bz2
import json
import re
import sqlite3
import tarfile
import tempfile
import time
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TATOEBA_DIR = ROOT / "tatoeba"
PACKS_DIR = ROOT / "packs"
KAIKKI_CACHE = ROOT / "kaikki"
DOWNLOADS_DIR = Path.home() / "Downloads"
USER_AGENT = "1000words-kaikki-expander/1.0"

# slug -> (kaikki_name, tatoeba_iso3)
LANG_MAP: dict[str, tuple[str, str]] = {
    "arabic": ("Arabic", "ara"),
    "bulgarian": ("Bulgarian", "bul"),
    "croatian": ("Croatian", "hrv"),
    "czech": ("Czech", "ces"),
    "danish": ("Danish", "dan"),
    "dutch": ("Dutch", "nld"),
    "estonian": ("Estonian", "est"),
    "finnish": ("Finnish", "fin"),
    "greek": ("Greek", "ell"),
    "hebrew": ("Hebrew", "heb"),
    "hindi": ("Hindi", "hin"),
    "hungarian": ("Hungarian", "hun"),
    "indonesian": ("Indonesian", "ind"),
    "italian": ("Italian", "ita"),
    "japanese": ("Japanese", "jpn"),
    "korean": ("Korean", "kor"),
    "mandarin": ("Chinese", "cmn"),
    "norwegian": ("Norwegian", "nob"),
    "polish": ("Polish", "pol"),
    "portuguese": ("Portuguese", "por"),
    "romanian": ("Romanian", "ron"),
    "russian": ("Russian", "rus"),
    "serbian": ("Serbian", "srp"),
    "slovak": ("Slovak", "slk"),
    "slovenian": ("Slovenian", "slv"),
    "swedish": ("Swedish", "swe"),
    "thai": ("Thai", "tha"),
    "turkish": ("Turkish", "tur"),
    "ukrainian": ("Ukrainian", "ukr"),
    "urdu": ("Urdu", "urd"),
    "vietnamese": ("Vietnamese", "vie"),
}

ALLOWED_POS = {
    "noun", "verb", "adj", "adv", "num", "pron", "postp", "prep", "conj", "det", "intj", "part"
}
BAD_TAGS = {
    "obsolete", "archaic", "historical", "dated", "misspelling",
    "form-of", "alt-of", "nonstandard", "rare",
}
META_GLOSS_PREFIXES = (
    "alternative form of",
    "alternative spelling of",
    "verbal noun of",
    "inflection of",
    "misspelling of",
    "abbreviation of",
    "plural of",
    "singular of",
    "passive of",
    "causative of",
    "past participle of",
    "present participle of",
    "diminutive of",
    "eye dialect spelling of",
)
META_GLOSS_SUBSTRINGS = (
    "the name of the latin script letter",
    "name of the letter",
    "name of the ",
)
TOKEN_RE = re.compile(r"\w+", re.UNICODE)


def norm_lower(s: str, slug: str) -> str:
    if slug == "turkish":
        return s.replace("İ", "i").replace("I", "ı").lower()
    return s.lower()


def clean_glosses(senses: list[dict], max_glosses: int = 2) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for s in senses:
        if "form_of" in s or "alt_of" in s:
            continue
        tags = set(s.get("tags", []))
        if tags & BAD_TAGS:
            continue
        for g in s.get("glosses", []):
            g = g.strip()
            if not g:
                continue
            gl = g.lower()
            if any(gl.startswith(p) for p in META_GLOSS_PREFIXES):
                continue
            if any(sub in gl for sub in META_GLOSS_SUBSTRINGS):
                continue
            if gl in seen:
                continue
            seen.add(gl)
            out.append(g)
            if len(out) >= max_glosses:
                return out
    return out


def ensure_kaikki_file(kaikki_name: str) -> tuple[Path, bool]:
    fname = f"kaikki.org-dictionary-{kaikki_name}.jsonl"
    for d in (DOWNLOADS_DIR, KAIKKI_CACHE):
        p = d / fname
        if p.exists() and p.stat().st_size > 0:
            return p, False

    KAIKKI_CACHE.mkdir(parents=True, exist_ok=True)
    dest = KAIKKI_CACHE / fname
    url = f"https://kaikki.org/dictionary/{kaikki_name}/{fname}"
    print(f"  Downloading {url}...")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=180) as resp, open(dest, "wb") as out:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            out.write(chunk)
    print(f"  Downloaded {dest.name} ({dest.stat().st_size / (1024*1024):.1f} MB)")
    return dest, True


def load_kaikki(path: Path, slug: str) -> tuple[list[dict], dict[str, set[str]]]:
    t0 = time.time()
    by_word: dict[str, dict] = {}
    form_to_lemmas: dict[str, set[str]] = defaultdict(set)
    total = 0

    with open(path, encoding="utf-8") as f:
        for line in f:
            total += 1
            d = json.loads(line)
            pos = d.get("pos")
            if pos not in ALLOWED_POS:
                continue
            word = d.get("word", "").strip()
            if not word or " " in word or "-" in word:
                continue
            if word[0].isupper() and slug not in ("arabic", "hebrew", "hindi", "japanese", "korean", "mandarin", "thai", "urdu"):
                continue
            senses = d.get("senses", [])
            if not senses:
                continue
            glosses = clean_glosses(senses, max_glosses=2)
            if not glosses:
                continue
            wl = norm_lower(word, slug)
            if len(wl) < 2 and slug not in ("mandarin", "japanese", "korean"):
                continue

            existing = by_word.get(wl)
            if existing is None:
                by_word[wl] = {
                    "word": wl,
                    "pos": pos,
                    "translation": glosses[0],
                    "alt_glosses": glosses[1:],
                }
            if pos == "verb":
                for fm in d.get("forms", []):
                    fv = norm_lower(fm.get("form", "").strip(), slug)
                    if fv and " " not in fv and "-" not in fv and len(fv) >= 3:
                        form_to_lemmas[fv].add(wl)

    entries = list(by_word.values())
    print(f"  Kaikki: {total} entries -> {len(entries)} unique lemmas ({time.time() - t0:.1f}s)")
    return entries, form_to_lemmas


def load_english_sentences() -> dict[int, str]:
    t0 = time.time()
    print("Loading Tatoeba English sentences...")
    eng: dict[int, str] = {}
    with bz2.open(TATOEBA_DIR / "eng_sentences.tsv.bz2", "rt", encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t", 2)
            if len(parts) == 3:
                eng[int(parts[0])] = parts[2]
    print(f"  {len(eng)} English sentences ({time.time() - t0:.1f}s)")
    return eng


def load_links_for_sids(src_sids: set[int], eng: dict[int, str]) -> dict[int, int]:
    t0 = time.time()
    s_to_e: dict[int, int] = {}
    with tarfile.open(TATOEBA_DIR / "links.tar.bz2", "r:bz2") as tf:
        for member in tf:
            if not member.isfile():
                continue
            f = tf.extractfile(member)
            assert f is not None
            for raw in f:
                parts = raw.decode("utf-8").rstrip("\n").split("\t")
                if len(parts) >= 2:
                    s_id = int(parts[0])
                    if s_id in src_sids and s_id not in s_to_e:
                        t_id = int(parts[1])
                        if t_id in eng:
                            s_to_e[s_id] = t_id
    print(f"  Linked {len(s_to_e)} sentences to English ({time.time() - t0:.1f}s)")
    return s_to_e


def match_tatoeba(
    slug: str,
    iso3: str,
    vocab: set[str],
    form_to_lemmas: dict[str, set[str]],
    eng: dict[int, str],
) -> tuple[Counter[str], dict[str, list[dict]]]:
    sent_path = TATOEBA_DIR / f"{iso3}_sentences.tsv.bz2"
    if not sent_path.exists():
        print(f"  No Tatoeba file {sent_path.name}; skipping frequency/examples")
        return Counter(), {}

    sents: dict[int, str] = {}
    counts: Counter[str] = Counter()
    with bz2.open(sent_path, "rt", encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t", 2)
            if len(parts) == 3:
                sid = int(parts[0])
                text = parts[2]
                sents[sid] = text
                for tok in TOKEN_RE.findall(norm_lower(text, slug)):
                    if tok in vocab:
                        counts[tok] += 1
                    elif tok in form_to_lemmas:
                        for lemma in form_to_lemmas[tok]:
                            if lemma in vocab:
                                counts[lemma] += 1

    print(f"  Tatoeba {iso3}: {len(sents)} sentences, {len(counts)} matched lemmas")
    s_to_e = load_links_for_sids(set(sents.keys()), eng)

    examples: dict[str, list[dict]] = defaultdict(list)
    for sid, tid in sorted(s_to_e.items(), key=lambda kv: len(sents[kv[0]])):
        text = sents[sid]
        if len(text) < 8 or len(text) > 100:
            continue
        en_text = eng[tid]
        matched: set[str] = set()
        for tok in TOKEN_RE.findall(norm_lower(text, slug)):
            if tok in vocab:
                matched.add(tok)
            elif tok in form_to_lemmas:
                matched.update(l for l in form_to_lemmas[tok] if l in vocab)
        for lemma in matched:
            if len(examples[lemma]) < 2:
                examples[lemma].append({"text": text, "en": en_text})

    return counts, examples


def merge_into_pack(slug: str, top_entries: list[dict]) -> None:
    pack_path = PACKS_DIR / f"{slug}.zip"
    if not pack_path.exists():
        print(f"  Missing {pack_path}, skipping merge")
        return

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        old_db = tmp / "old_pack.db"
        new_db = tmp / "new_pack.db"
        audio_files: list[tuple[str, bytes]] = []

        with zipfile.ZipFile(pack_path, "r") as zf:
            manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
            old_db.write_bytes(zf.read("pack.db"))
            for info in zf.infolist():
                if info.filename.startswith("audio/"):
                    audio_files.append((info.filename, zf.read(info.filename)))

        conn = sqlite3.connect(old_db)
        try:
            cols = [r[1] for r in conn.execute("PRAGMA table_info(words)").fetchall()]
            has_src = "audio_source_id" in cols
            src_rows = conn.execute("SELECT id, name, is_tts FROM audio_source").fetchall() if has_src else []
            if has_src:
                existing_rows = conn.execute(
                    "SELECT idx, rank, word, translation, pos, cefr, reading, audio, audio_source_id, sentences_json "
                    "FROM words ORDER BY rank ASC"
                ).fetchall()
            else:
                existing_rows = [
                    (*r, None, r[-1]) if False else (r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], None, r[8])
                    for r in conn.execute(
                        "SELECT idx, rank, word, translation, pos, cefr, reading, audio, sentences_json "
                        "FROM words ORDER BY rank ASC"
                    ).fetchall()
                ]
        finally:
            conn.close()

        seen = {norm_lower(r[2], slug) for r in existing_rows}
        next_idx = len(existing_rows)
        next_rank = max((r[1] for r in existing_rows), default=0) + 1

        new_rows = list(existing_rows)
        added = 0
        for e in top_entries:
            wl = norm_lower(e["word"], slug)
            if wl in seen:
                continue
            seen.add(wl)
            new_rows.append((
                next_idx,
                next_rank,
                e["word"],
                e.get("translation", ""),
                e.get("pos", ""),
                "",
                None,
                None,
                None,
                json.dumps(e.get("examples", []), ensure_ascii=False),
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
                CREATE TABLE audio_source (
                    id INTEGER PRIMARY KEY,
                    name TEXT NOT NULL UNIQUE,
                    is_tts INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            if src_rows:
                pconn.executemany("INSERT INTO audio_source VALUES (?, ?, ?)", src_rows)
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
            pconn.executemany("INSERT INTO words VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", new_rows)
            pconn.commit()
        finally:
            pconn.close()

        with zipfile.ZipFile(pack_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
            zf.write(new_db, arcname="pack.db")
            for arc_name, data in audio_files:
                zf.writestr(arc_name, data)

    size_mb = pack_path.stat().st_size / (1024 * 1024)
    print(f"  Merged {pack_path.name}: {len(existing_rows)} existing + {added} new = {len(new_rows)} words ({size_mb:.2f} MB)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Expand language packs using Kaikki + Tatoeba")
    parser.add_argument("languages", nargs="*", help="Language slugs (default: all except turkish)")
    parser.add_argument("--limit", type=int, default=10000, help="Top N Kaikki lemmas to select")
    parser.add_argument("--cleanup", action="store_true", help="Delete newly downloaded Kaikki jsonl after processing")
    args = parser.parse_args()

    targets = args.languages if args.languages else sorted(k for k in LANG_MAP if k != "turkish")
    eng = load_english_sentences()

    for slug in targets:
        if slug not in LANG_MAP:
            print(f"[{slug}] Unknown language slug, skipping")
            continue
        kaikki_name, iso3 = LANG_MAP[slug]
        print(f"\n[{slug}] ({kaikki_name} / {iso3})")
        downloaded = False
        kpath: Path | None = None
        try:
            kpath, downloaded = ensure_kaikki_file(kaikki_name)
            entries, form_to_lemmas = load_kaikki(kpath, slug)
            vocab = {e["word"] for e in entries}
            counts, examples = match_tatoeba(slug, iso3, vocab, form_to_lemmas, eng)
            for e in entries:
                wl = e["word"]
                e["count"] = counts.get(wl, 0)
                e["examples"] = examples.get(wl, [])
            entries.sort(key=lambda e: (-e["count"], -len(e["examples"]), e["word"]))
            merge_into_pack(slug, entries[: args.limit])
        except Exception as exc:
            print(f"[{slug}] ERROR: {exc}")
        finally:
            if args.cleanup and downloaded and kpath and kpath.exists():
                kpath.unlink(missing_ok=True)
                print(f"  Cleaned up {kpath.name}")


if __name__ == "__main__":
    main()
