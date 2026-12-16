#!/usr/bin/env python3
"""
Render the social preview image site/public/og.png (1200x630): a static frame of the home-page
sky map (site/src/components/home/SkyMap.astro) with the atlas title.

Standard library only. Reads site/src/data/atlas.json (run scripts/build_graph.py first), writes
an SVG next to the PNG, and rasterizes it with headless Google Chrome when installed, else with
macOS `qlmanage`. Star positions use the same hash and axis as the live map.

    .venv/bin/python scripts/make_og.py
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ATLAS = ROOT / "site" / "src" / "data" / "atlas.json"
OUT_PNG = ROOT / "site" / "public" / "og.png"
OUT_SVG = ROOT / "docs" / "images" / "og.svg"
W, H = 1200, 630

# Dark-theme paradigm hues (site/src/styles/tokens.css, the .dark-band palette).
COLS = {
    "selection": "#a4a8b1", "bilevel": "#9da1ee", "surrogate-matching": "#86b8ea", "decoupled": "#e4b366",
    "generative": "#c7a0ea", "orthogonal": "#7fd0b1", "lens": "#eb8ea7",
}
ROW_NAME = {
    "selection": "P0 Selection", "bilevel": "P1 Bi-level", "surrogate-matching": "P2 Surrogate matching",
    "decoupled": "P3 Decoupled", "generative": "P4 Generative priors", "orthogonal": "Design choices",
    "lens": "Understanding & trust",
}
TIER_R = {"landmark": 4.6, "core": 3.3, "notable": 2.3, "catalogued": 1.7}
CHROME = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def fnv(s: str, salt: int) -> float:
    """Same stable pseudo-random as the map's hash()."""
    h = (2166136261 ^ salt) & 0xFFFFFFFF
    for ch in s:
        h = ((h ^ ord(ch)) * 16777619) & 0xFFFFFFFF
    return (h % 10000) / 10000


def year_of(d: str) -> float:
    parts = [int(x) for x in str(d).split("-")]
    y = parts[0]
    m = parts[1] if len(parts) > 1 else 1
    day = parts[2] if len(parts) > 2 else 15
    return y + (m - 1) / 12 + (day - 1) / 365


def build_svg(atlas: dict) -> str:
    pds = [p["id"] for p in atlas["paradigms"]]
    fam_pd = {f["id"]: f["paradigm"] for f in atlas["families"]}
    papers = sorted(atlas["papers"], key=lambda p: (p["date"], p["id"]))
    max_y = max(year_of(p["date"]) for p in papers) + 0.5

    bx, by, bw, bh = 70, 205, 880, 360
    row_h = bh / len(pds)

    def ux(y: float) -> float:
        if y < 2018:
            return 0.1 * max(0.0, y - 2009) / 9
        if y < 2022:
            return 0.1 + 0.2 * (y - 2018) / 4
        return 0.3 + 0.7 * (y - 2022) / (max_y - 2022)

    def row_y(r: int) -> float:
        return by + (r + 0.5) * row_h

    out = []
    # Dust.
    for i in range(int(W * H / 3800)):
        x, y, r, b = fnv(f"d{i}", 4) * W, fnv(f"d{i}", 5) * H, fnv(f"d{i}", 6) * 1.1 + 0.3, fnv(f"d{i}", 8)
        fill = "#c9d3f0" if b > 0.85 else "#8f98b3"
        out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{r:.1f}" height="{r:.1f}" fill="{fill}" opacity="0.28"/>')
    # Row guides and names.
    for r, pid in enumerate(pds):
        y = row_y(r)
        out.append(f'<line x1="{bx}" y1="{y:.1f}" x2="{bx + bw}" y2="{y:.1f}" stroke="{COLS[pid]}" '
                   f'stroke-opacity="0.09" stroke-dasharray="2 6"/>')
        out.append(f'<text x="{bx + bw + 24}" y="{y + 4:.1f}" fill="{COLS[pid]}" fill-opacity="0.9" '
                   f'class="mono" font-size="12">{escape(ROW_NAME.get(pid, pid))}</text>')
    # Axis.
    ay = by + bh + 8
    out.append(f'<rect x="{bx}" y="{ay}" width="{bw}" height="1" fill="#6a7189" opacity="0.4"/>')
    for yr in [2009, 2018, 2020, 2022, 2023, 2024, 2025, 2026]:
        x = bx + ux(yr) * bw
        out.append(f'<rect x="{x:.1f}" y="{ay}" width="1" height="4" fill="#6a7189"/>')
        out.append(f'<text x="{x:.1f}" y="{ay + 18}" fill="#6a7189" class="mono" font-size="11" '
                   f'text-anchor="middle">{yr}</text>')

    stars, at = [], {}
    for p in papers:
        rows = sorted({pds.index(fam_pd[f]) for f in p["families"] if fam_pd.get(f) in pds})
        rows = rows or [pds.index("lens")]
        x = bx + ux(year_of(p["date"])) * bw + (fnv(p["id"], 1) - 0.5) * 6
        mine = [(x, row_y(r) + (fnv(p["id"], 2 + k) - 0.5) * 2 * row_h * 0.34, r, p) for k, r in enumerate(rows)]
        at[p["id"]] = mine
        stars.extend(mine)
        for a, b in zip(mine, mine[1:]):
            out.append(f'<line x1="{a[0]:.1f}" y1="{a[1]:.1f}" x2="{b[0]:.1f}" y2="{b[1]:.1f}" '
                       f'stroke="#c9cdd8" stroke-opacity="0.045"/>')
    # Threads: family arcs (plus landmark/core members when the arc is short), in date order.
    order = {p["id"]: i for i, p in enumerate(papers)}
    for f in atlas["families"]:
        r = pds.index(f["paradigm"])
        arc = [a["paper"] for a in f.get("arc") or [] if a["paper"] in at]
        strong = [p["id"] for p in papers if f["id"] in p["families"] and p["tier"] in ("landmark", "core")]
        seq = sorted(set(arc if len(arc) >= 4 else arc + strong), key=order.get)
        pick = lambda pid: next((s for s in at[pid] if s[2] == r), at[pid][0])  # noqa: E731
        for a, b in zip(seq, seq[1:]):
            (x1, y1, *_), (x2, y2, *_) = pick(a), pick(b)
            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2 - min(34, abs(x2 - x1) * 0.22) - 5
            out.append(f'<path d="M{x1:.1f},{y1:.1f} Q{cx:.1f},{cy:.1f} {x2:.1f},{y2:.1f}" fill="none" '
                       f'stroke="{COLS[f["paradigm"]]}" stroke-opacity="0.28"/>')
    # Stars, small first.
    for x, y, r, p in sorted(stars, key=lambda s: -list(TIER_R).index(s[3]["tier"])):
        col, rad = COLS[pds[r]], TIER_R.get(p["tier"], 1.7)
        if p["tier"] in ("landmark", "core"):
            k = 4.2 if p["tier"] == "landmark" else 3
            out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{rad * k:.1f}" fill="url(#halo-{pds[r]})" '
                       f'opacity="{0.5 if p["tier"] == "landmark" else 0.3}"/>')
        fill = "#ffffff" if p["tier"] == "landmark" else col
        op = 0.62 if p["tier"] == "catalogued" else 1
        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{rad}" fill="{fill}" opacity="{op}"/>')
    # Names: landmarks with a short name, greedy, no overlaps.
    boxes = []
    for x, y, r, p in stars:
        if p["tier"] != "landmark" or not p.get("short") or at[p["id"]][0][2] != r:
            continue
        text = p["short"] if len(p["short"]) <= 18 else p["short"][:16].rstrip() + "…"
        w, h = len(text) * 6.6, 13
        for tx, ty in ((x + 8, y - h - 1), (x - 8 - w, y - h - 1), (x + 8, y + 2), (x - 8 - w, y + 2)):
            if tx < bx - 4 or tx + w > bx + bw + 10:
                continue
            if any(tx < o[0] + o[2] + 3 and o[0] < tx + w + 3 and ty < o[1] + o[3] and o[1] < ty + h for o in boxes):
                continue
            boxes.append((tx, ty, w, h))
            out.append(f'<text x="{tx:.1f}" y="{ty + h - 3:.1f}" class="mono label" font-size="11">{escape(text)}</text>')
            break

    halos = "".join(
        f'<radialGradient id="halo-{k}"><stop offset="0" stop-color="{v}"/><stop offset="1" stop-color="{v}" '
        f'stop-opacity="0"/></radialGradient>' for k, v in COLS.items())
    st = atlas["stats"]
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">
<defs>
<radialGradient id="glow1" cx="0.68" cy="0.55" r="0.6"><stop offset="0" stop-color="#404e8c" stop-opacity="0.24"/><stop offset="1" stop-color="#404e8c" stop-opacity="0"/></radialGradient>
<radialGradient id="glow2" cx="0.12" cy="0.9" r="0.45"><stop offset="0" stop-color="#784696" stop-opacity="0.14"/><stop offset="1" stop-color="#784696" stop-opacity="0"/></radialGradient>
{halos}
<style>
.mono {{ font-family: "JetBrains Mono", Menlo, "SF Mono", monospace; }}
.serif {{ font-family: Newsreader, Georgia, "Times New Roman", serif; }}
.sans {{ font-family: Inter, -apple-system, "Helvetica Neue", Arial, sans-serif; }}
.label {{ fill: #eef0f6; paint-order: stroke; stroke: #0b0d14; stroke-width: 3px; stroke-linejoin: round; }}
</style>
</defs>
<rect width="{W}" height="{H}" fill="#0b0d14"/>
<rect width="{W}" height="{H}" fill="url(#glow1)"/>
<rect width="{W}" height="{H}" fill="url(#glow2)"/>
{chr(10).join(out)}
<text x="70" y="78" class="serif" font-size="46" font-weight="600" fill="#f1f2f5">Dataset Condensation Atlas</text>
<text x="70" y="118" class="sans" font-size="21" fill="#c3c8d4">How do you make a small dataset train like a large one?</text>
<text x="70" y="152" class="mono" font-size="13" fill="#8f95a8">{st["papers"]} papers · {st["families"]} families · {st["settings"]} settings · 2009–{str(st["newest_paper"])[:4]} · each star a paper, by year and paradigm</text>
</svg>
"""


def rasterize(svg: Path, png: Path) -> bool:
    if CHROME.exists():
        with tempfile.TemporaryDirectory() as tmp:
            html = Path(tmp) / "og.html"
            html.write_text(f'<html><body style="margin:0;background:#0b0d14">{svg.read_text()}</body></html>')
            shot = Path(tmp) / "og.png"
            r = subprocess.run([str(CHROME), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                                f"--screenshot={shot}", f"--window-size={W},{H}", "--force-device-scale-factor=1",
                                f"--user-data-dir={tmp}/profile", html.as_uri()],
                               capture_output=True, text=True, timeout=120)
            if shot.exists():
                shutil.copyfile(shot, png)
                return True
            print(r.stderr[-500:], file=sys.stderr)
    if shutil.which("qlmanage"):
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["qlmanage", "-t", "-s", str(W), "-o", tmp, str(svg)], capture_output=True, timeout=120)
            out = Path(tmp) / f"{svg.name}.png"
            if out.exists():
                shutil.copyfile(out, png)
                return True
    return False


def main() -> int:
    atlas = json.loads(ATLAS.read_text())
    OUT_SVG.parent.mkdir(parents=True, exist_ok=True)
    OUT_SVG.write_text(build_svg(atlas))
    if not rasterize(OUT_SVG, OUT_PNG):
        print("ERROR: no rasterizer found (Google Chrome or qlmanage); SVG written to "
              f"{OUT_SVG.relative_to(ROOT)}", file=sys.stderr)
        return 1
    print(f"Wrote {OUT_PNG.relative_to(ROOT)} and {OUT_SVG.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
