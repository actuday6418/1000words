# Word-a-Day Language Learning

Minimal M3 Android home-screen language learning widget.

## Data & Sources

- **Vocabulary & Audio (`lenguia.com`):** Top 1,000 most common words per language (`rank`, `word`, `translation`, `pos`, `cefr`, plus language-specific metadata like `reading`/`jlpt` for Japanese and `pinyin`/`hsk` for Mandarin) and primary-voice MP3 pronunciations (`29,448` downloaded, `255.1 MB`).
  - Languages: `arabic`, `bulgarian`, `croatian`, `czech`, `danish`, `dutch`, `estonian`, `finnish`, `greek`, `hebrew`, `hindi`, `hungarian`, `indonesian`, `italian`, `japanese`, `korean`, `mandarin`, `norwegian`, `polish`, `portuguese`, `romanian`, `russian`, `serbian`, `slovak`, `slovenian`, `swedish`, `thai`, `turkish`, `ukrainian`, `urdu`, `vietnamese`.
- **Example Sentences (`tatoeba.org`):** Official per-language exports (`*_sentences.tsv.bz2`), `links.tar.bz2`, and `sentences_base.tar.bz2` (`3,910,956` translated sentences, `11,508,071` word-sentence links).

## Repository Structure

- `raw/<lang>.html` — Cached raw HTML pages from Lenguia.
- `audio/<lang>/<voice>/<rank>-<slug>.mp3` — Downloaded pronunciation audio files.
- `tatoeba/` — Cached Tatoeba `.bz2` / `.tar.bz2` exports.
- `words.db` — SQLite database containing:
  - `languages` — Language metadata, voice config, raw file path, fetch timestamp.
  - `words` — 31,000 words (`rank` 1–1000, `word`, `translation`, `pos`, `cefr`, `extra_json`).
  - `audio_files` — Download status, URL, local path, HTTP status, file size.
  - `tatoeba_sentences` — All translated sentences with `english_text` and `is_original`.
  - `word_sentences` — Indexed by `(word_id, untaught_count ASC, max_rank ASC, is_original DESC, sentence_len ASC)` to prioritize sentences using already-taught words, then original sentences, then shortest.
- Scripts: `scrape.py`, `download_audio.py`, `download_tatoeba.py`, `index_tatoeba.py`.

## Planned App & DevOps Workflow

1. **Dev Environment (`flake.nix`):** Minimal Nix dev shell with JDK 17, Gradle, Android SDK (Platform 35, Build-Tools 35.0.0), and `adb` for testing on a physical device (`nix develop` -> `adb devices`).
2. **Language Packs:** Bundle each language's words, top-ranked example sentences, and MP3s into compact packs hosted on GitHub.
3. **Android App:**
   - **Configuration UI:** Minimal Material 3 Expressive (M3E) interface to pick a language, download/update its pack from GitHub, and configure daily word preferences.
   - **Widget:** Jetpack Glance home-screen widget displaying one word per day with meaning, translation, pronunciation playback, and example sentence.
