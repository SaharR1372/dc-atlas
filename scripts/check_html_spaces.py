#!/usr/bin/env python3
"""Fail when the built site glues a word to an inline element ("curated by<a>Name</a>list").

Astro drops the line break between a text node and the next inline element when the template wraps
lines, so a missing `{" "}` silently removes a space. This scans the built HTML (default: site/dist)
for a letter or punctuation directly before an opening <a>/<strong>/<em>/<code>, or a letter directly
after the closing tag. Content of <svg>, <script>, <style>, <pre> and <code> is ignored.

Usage: python scripts/check_html_spaces.py [DIST_DIR]
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

INLINE = r"(?:a|strong|em|code)"
BEFORE = re.compile(rf"[A-Za-z.,;:]<{INLINE}[\s>]")
AFTER = re.compile(rf"</{INLINE}>[A-Za-z]")
# Whole elements whose contents are not prose.
DROP = re.compile(r"<(svg|script|style|pre)\b.*?</\1\s*>", re.S | re.I)
# Verbatim arXiv abstracts keep their authors' formatting (e.g. bold initials: <strong>D</strong>ataset).
VERBATIM = re.compile(r"<p\b[^>]*data-verbatim[^>]*>.*?</p>", re.S | re.I)
# Keep <code> tags (a missing space around them is still a bug) but blank what is inside.
CODE = re.compile(r"(<code\b[^>]*>).*?(</code>)", re.S | re.I)
# Tags themselves can contain ">" or "<" only inside quoted attributes; blank attribute values.
ATTR = re.compile(r'="[^"]*"')


def scan(html: str) -> list[str]:
    html = VERBATIM.sub(" ", DROP.sub(" ", html))
    html = CODE.sub(r"\1x\2", html)
    html = ATTR.sub('=""', html)
    hits = []
    for pat in (BEFORE, AFTER):
        for m in pat.finditer(html):
            ctx = html[max(0, m.start() - 40): m.end() + 30]
            hits.append(re.sub(r"\s+", " ", ctx))
    return hits


def main(argv: list[str]) -> int:
    dist = Path(argv[1]) if len(argv) > 1 else Path(__file__).resolve().parent.parent / "site" / "dist"
    if not dist.is_dir():
        print(f"check_html_spaces: no build at {dist}", file=sys.stderr)
        return 2
    total, pages = 0, 0
    for f in sorted(dist.rglob("*.html")):
        hits = scan(f.read_text(encoding="utf-8", errors="replace"))
        if not hits:
            continue
        pages += 1
        total += len(hits)
        for h in hits[:5]:
            print(f"{f.relative_to(dist)}: …{h}…")
        if len(hits) > 5:
            print(f"{f.relative_to(dist)}: … and {len(hits) - 5} more")
    if total:
        print(f"check_html_spaces: {total} missing space(s) on {pages} page(s). Add {{\" \"}} at the wrapped line.",
              file=sys.stderr)
        return 1
    print("check_html_spaces: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
