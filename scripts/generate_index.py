#!/usr/bin/env python3
"""Generate packs/index.json from packs/*.zip."""

import json
import zipfile
from pathlib import Path

PACKS_DIR = Path("packs")


def main() -> None:
    index = []
    for zp in sorted(PACKS_DIR.glob("*.zip")):
        with zipfile.ZipFile(zp) as zf:
            m = json.loads(zf.read("manifest.json"))
        index.append(
            {
                "slug": m["slug"],
                "name": m["name"],
                "flag": m.get("flag", ""),
                "word_count": m.get("word_count", 0),
                "size_bytes": zp.stat().st_size,
            }
        )

    out = PACKS_DIR / "index.json"
    out.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n")
    print(f"Wrote {out} ({len(index)} languages)")


if __name__ == "__main__":
    main()
