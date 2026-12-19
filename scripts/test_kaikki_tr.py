#!/usr/bin/env python3
"""Filter Kaikki Turkish JSONL to clean lemmas, rank by Tatoeba frequency,
and attach up to 2 short English-translated Tatoeba example sentences.
"""

from __future__ import annotations

import bz2
import json
import re
import tarfile
import time
from collections import Counter, defaultdict
from pathlib import Path

KAIKKI_PATH = Path.home() / "Downloads" / "kaikki.org-dictionary-Turkish.jsonl"
ROOT = Path(__file__).resolve().parent.parent
TATOEBA_DIR = ROOT / "tatoeba"
OUT_PATH = ROOT / "kaikki_tr_10k.json"

ALLOWED_POS = {
    "noun", "verb", "adj", "adv", "num", "pron", "postp", "conj", "det", "intj", "part"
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
    "name of the turkish letter",
)

TOKEN_RE = re.compile(r"\w+", re.UNICODE)


def tr_lower(s: str) -> str:
    """Turkish-aware lowercase (avoids İ -> i + combining dot above)."""
    return s.replace("İ", "i").replace("I", "ı").lower()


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


def load_kaikki(path: Path) -> tuple[list[dict], dict[str, set[str]]]:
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
            # Drop capitalized proper nouns / demonyms leaking as nouns
            if word[0].isupper():
                continue
            senses = d.get("senses", [])
            if not senses:
                continue
            glosses = clean_glosses(senses, max_glosses=2)
            if not glosses:
                continue

            wl = tr_lower(word)
            if len(wl) < 2 and wl != "o":
                continue
            existing = by_word.get(wl)
            if existing is None:
                by_word[wl] = {
                    "word": wl,
                    "pos": pos,
                    "all_pos": [pos],
                    "translation": glosses[0],
                    "alt_glosses": glosses[1:],
                }
            else:
                if pos not in existing["all_pos"]:
                    existing["all_pos"].append(pos)
                seen_g = {existing["translation"].lower()} | {g.lower() for g in existing["alt_glosses"]}
                for g in glosses:
                    if g.lower() not in seen_g and len(existing["alt_glosses"]) < 2:
                        existing["alt_glosses"].append(g)
                        seen_g.add(g.lower())

            # Map verb inflectional forms from Kaikki back to the infinitive lemma
            if pos == "verb":
                for fm in d.get("forms", []):
                    fv = tr_lower(fm.get("form", "").strip())
                    if fv and " " not in fv and "-" not in fv and len(fv) >= 3:
                        form_to_lemmas[fv].add(wl)

    entries = list(by_word.values())
    print(
        f"Kaikki: parsed {total} entries -> {len(entries)} unique lowercase lemmas "
        f"({len(form_to_lemmas)} verb forms mapped) in {time.time() - t0:.1f}s"
    )
    return entries, form_to_lemmas


def load_tatoeba_tr(
    tatoeba_dir: Path,
    vocab: set[str],
    form_to_lemmas: dict[str, set[str]],
) -> tuple[Counter[str], dict[str, list[dict]]]:
    t0 = time.time()
    print("Loading English sentences...")
    eng: dict[int, str] = {}
    with bz2.open(tatoeba_dir / "eng_sentences.tsv.bz2", "rt", encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t", 2)
            if len(parts) == 3:
                eng[int(parts[0])] = parts[2]
    print(f"  {len(eng)} English sentences ({time.time() - t0:.1f}s)")

    t1 = time.time()
    print("Loading Turkish sentences...")
    tur: dict[int, str] = {}
    token_counts: Counter[str] = Counter()
    with bz2.open(tatoeba_dir / "tur_sentences.tsv.bz2", "rt", encoding="utf-8") as f:
        for line in f:
            parts = line.rstrip("\n").split("\t", 2)
            if len(parts) == 3:
                sid = int(parts[0])
                text = parts[2]
                tur[sid] = text
                for tok in TOKEN_RE.findall(tr_lower(text)):
                    if tok in vocab:
                        token_counts[tok] += 1
                    elif tok in form_to_lemmas:
                        for lemma in form_to_lemmas[tok]:
                            if lemma in vocab:
                                token_counts[lemma] += 1
    print(f"  {len(tur)} Turkish sentences, {len(token_counts)} matched vocab lemmas ({time.time() - t1:.1f}s)")

    t2 = time.time()
    print("Loading links.tar.bz2 (Turkish -> English)...")
    tr_to_en: dict[int, int] = {}
    with tarfile.open(tatoeba_dir / "links.tar.bz2", "r:bz2") as tf:
        for member in tf:
            if not member.isfile():
                continue
            f = tf.extractfile(member)
            assert f is not None
            for raw in f:
                parts = raw.decode("utf-8").rstrip("\n").split("\t")
                if len(parts) >= 2:
                    s_id = int(parts[0])
                    if s_id in tur and s_id not in tr_to_en:
                        t_id = int(parts[1])
                        if t_id in eng:
                            tr_to_en[s_id] = t_id
    print(f"  {len(tr_to_en)} Turkish sentences linked to English ({time.time() - t2:.1f}s)")

    # Collect up to 2 short sentences per lemma (preferring 12..100 chars)
    t3 = time.time()
    examples: dict[str, list[dict]] = defaultdict(list)
    for sid, tid in sorted(tr_to_en.items(), key=lambda kv: len(tur[kv[0]])):
        tr_text = tur[sid]
        if len(tr_text) < 12 or len(tr_text) > 100:
            continue
        en_text = eng[tid]
        matched_lemmas: set[str] = set()
        for tok in TOKEN_RE.findall(tr_lower(tr_text)):
            if tok in vocab:
                matched_lemmas.add(tok)
            elif tok in form_to_lemmas:
                matched_lemmas.update(l for l in form_to_lemmas[tok] if l in vocab)
        for lemma in matched_lemmas:
            if len(examples[lemma]) < 2:
                examples[lemma].append({"tr": tr_text, "en": en_text, "sid": sid})
    print(f"  Collected example sentences for {len(examples)} lemmas ({time.time() - t3:.1f}s)")

    return token_counts, examples


def main() -> None:
    if not KAIKKI_PATH.exists():
        raise SystemExit(f"Missing {KAIKKI_PATH}")

    entries, form_to_lemmas = load_kaikki(KAIKKI_PATH)
    vocab = {e["word"] for e in entries}
    token_counts, examples = load_tatoeba_tr(TATOEBA_DIR, vocab, form_to_lemmas)

    for e in entries:
        wl = e["word"].lower()
        e["tatoeba_count"] = token_counts.get(wl, 0)
        e["examples"] = examples.get(wl, [])

    # Sort by Tatoeba count desc, then has examples, then word
    entries.sort(key=lambda e: (-e["tatoeba_count"], -len(e["examples"]), e["word"].lower()))

    top_10k = entries[:10000]
    with_examples = sum(1 for e in top_10k if e["examples"])
    with_count = sum(1 for e in top_10k if e["tatoeba_count"] > 0)

    print(f"\nTop 10,000 summary:")
    print(f"  With Tatoeba count > 0: {with_count}")
    print(f"  With English-linked example sentences: {with_examples}")

    OUT_PATH.write_text(json.dumps(top_10k, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  Wrote {OUT_PATH}")

    print("\nSample entries:")
    for label, idx in [("Top 5", range(0, 5)), ("Around #1000", range(998, 1002)), ("Around #5000", range(4998, 5002))]:
        print(f"--- {label} ---")
        for i in idx:
            e = top_10k[i]
            ex = e["examples"][0]["tr"] if e["examples"] else "(no example)"
            print(f"  #{i+1} {e['word']} ({e['pos']}) [{e['tatoeba_count']}]: {e['translation']} | e.g. {ex}")


if __name__ == "__main__":
    main()
