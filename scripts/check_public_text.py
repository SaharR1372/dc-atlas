#!/usr/bin/env python3
"""Fail the build if a public page shows internal bookkeeping.

The site is for readers. Workflow vocabulary (watchlist sizes, admission rules, hidden counts, decision ids,
review-pipeline roles) belongs in the data and the working notes, never in page text. This scans the visible
text of every built page (scripts and styles removed) for those terms.

    python scripts/check_public_text.py site/dist
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

# Term -> why it is internal. Matched case-insensitively on whole words.
FORBIDDEN = {
    r"watch ?list": "watchlist sizes and status are internal",
    r"papers shown|more on the watchlist|not yet listed": "implies a hidden backlog",
    r"admission rule|admitted because": "internal inclusion rule",
    r"D0\d\d": "decision-log ids",
    r"embargo": "embargo handling is internal",
    r"codex|GPT reviewer|the judge|held for review": "review-pipeline roles",
    r"TODO|TBD|FIXME|lorem ipsum": "unfinished text",
    r"undefined|NaN|\[object Object\]": "rendering bug",
}
PAT = re.compile("|".join(f"(?P<g{i}>\\b(?:{p})\\b)" for i, p in enumerate(FORBIDDEN)), re.I)
REASONS = list(FORBIDDEN.values())


def visible_text(page: str) -> str:
    page = re.sub(r"<(script|style|template)\b.*?</\1>", " ", page, flags=re.S | re.I)
    page = re.sub(r"<!--.*?-->", " ", page, flags=re.S)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))


def main(dist: str) -> int:
    hits = []
    for f in sorted(Path(dist).rglob("*.html")):
        text = visible_text(f.read_text(errors="ignore"))
        for m in PAT.finditer(text):
            i = int(m.lastgroup[1:])
            hits.append(f"{f.relative_to(dist)}: '{m.group(0)}' ({REASONS[i]}): …{text[max(0, m.start() - 50):m.end() + 50]}…")
    for h in hits[:40]:
        print(h)
    print(f"check_public_text: {'OK' if not hits else f'{len(hits)} problem(s)'}")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "site/dist"))
