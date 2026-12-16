#!/usr/bin/env python3
"""
Fetch arXiv metadata (title, authors, v1 date, abstract) into data/cache/arxiv.json so every
paper entry can be checked against its primary source (D004).

Two sources, same data:
  * abs  — the arxiv.org/abs/<id> page's Highwire `citation_*` meta tags (default). One request
           per paper, throttled. Robust when the API is rate-limiting.
  * api  — export.arxiv.org/api/query, batched. Faster, but returns HTTP 429 under load.

arXiv metadata, including abstracts, is released under CC0, which is why the atlas can store and
display arXiv abstracts verbatim. Abstracts from other venues are never copied.

Usage:
    python scripts/fetch_arxiv.py 2203.11932 2006.05929
    python scripts/fetch_arxiv.py --from-candidates         # data/cache/awesome-candidates.json
    python scripts/fetch_arxiv.py --from-jsonl FILE         # a recon JSONL file with "arxiv" fields
    python scripts/fetch_arxiv.py --from-papers             # data/papers/*.yaml
    python scripts/fetch_arxiv.py --source api ...          # use the batch API instead
    python scripts/fetch_arxiv.py --refresh ...             # ignore the cache
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime
from pathlib import Path

import requests
import yaml

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "cache" / "arxiv.json"
API = "https://export.arxiv.org/api/query"
ABS = "https://arxiv.org/abs/{}"
NS = {"a": "http://www.w3.org/2005/Atom"}
UA = {"User-Agent": "dataset-condensation-atlas/1.0 (research atlas; metadata verification)"}


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(s or "")).strip()


def _get(url: str, params: dict | None = None, retries: int = 6, base_wait: float = 5.0) -> requests.Response | None:
    for attempt in range(retries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=60)
        except requests.RequestException as e:
            print(f"  network error {e}; retrying", file=sys.stderr)
            time.sleep(base_wait * 2 ** attempt)
            continue
        if r.status_code == 404:
            return None
        if r.status_code in (403, 429, 500, 502, 503, 504):
            wait = base_wait * 2 ** attempt
            print(f"  {r.status_code} from {url}; retry in {wait:.0f}s", file=sys.stderr)
            time.sleep(wait)
            continue
        return r
    return None


def fetch_abs(aid: str) -> dict | None:
    r = _get(ABS.format(aid))
    if r is None:
        return None
    t = r.text

    def metas(name: str) -> list[str]:
        return [_clean(m) for m in re.findall(rf'<meta name="{name}" content="([^"]*)"', t)]

    title = (metas("citation_title") or [""])[0]
    if not title:
        return None
    authors = []
    for a in metas("citation_author"):
        last, _, first = a.partition(",")
        authors.append(f"{first.strip()} {last.strip()}".strip() if first else a)
    abstract = (metas("citation_abstract") or [""])[0]
    published = ""
    m = re.search(r"\[Submitted on (\d{1,2} \w{3} \d{4})", t)
    if m:
        published = datetime.strptime(m.group(1), "%d %b %Y").strftime("%Y-%m-%d")
    elif metas("citation_date"):
        published = metas("citation_date")[0].replace("/", "-")
    comments = re.search(r'<td class="tablecell comments[^"]*">(.*?)</td>', t, re.S)
    jref = re.search(r'<td class="tablecell jref">(.*?)</td>', t, re.S)
    versions = re.findall(r"\[v(\d+)\]", t)
    return {
        "arxiv": aid,
        "latest_version": f"v{max(map(int, versions))}" if versions else "",
        "title": title,
        "authors": authors,
        "published": published,
        "abstract": abstract,
        "comment": _clean(re.sub(r"<[^>]+>", "", comments.group(1))) if comments else "",
        "journal_ref": _clean(re.sub(r"<[^>]+>", "", jref.group(1))) if jref else "",
        "fetched_on": time.strftime("%Y-%m-%d"),
        "fetched_from": "arxiv-abs",
    }


def fetch_api_batch(ids: list[str]) -> dict[str, dict]:
    r = _get(API, params={"id_list": ",".join(ids), "max_results": len(ids)})
    if r is None:
        return {}
    try:
        root = ET.fromstring(r.text)
    except ET.ParseError:
        print("  API returned non-XML; skipping batch", file=sys.stderr)
        return {}
    out = {}
    for e in root.findall("a:entry", NS):
        m = re.search(r"abs/(\d{4}\.\d{4,5})(v\d+)?", e.findtext("a:id", default="", namespaces=NS))
        title = _clean(e.findtext("a:title", default="", namespaces=NS))
        if not m or title.lower() == "error":
            continue
        out[m.group(1)] = {
            "arxiv": m.group(1), "latest_version": m.group(2) or "", "title": title,
            "authors": [_clean(a.findtext("a:name", default="", namespaces=NS)) for a in e.findall("a:author", NS)],
            "published": (e.findtext("a:published", default="", namespaces=NS) or "")[:10],
            "abstract": _clean(e.findtext("a:summary", default="", namespaces=NS)),
            "comment": "", "journal_ref": "", "fetched_on": time.strftime("%Y-%m-%d"), "fetched_from": "arxiv-api",
        }
    return out


def load_cache() -> dict:
    return json.loads(CACHE.read_text()) if CACHE.exists() else {}


def save_cache(cache: dict) -> None:
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_text(json.dumps(dict(sorted(cache.items())), indent=1, ensure_ascii=False) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("ids", nargs="*")
    ap.add_argument("--from-candidates", action="store_true")
    ap.add_argument("--from-jsonl", type=Path)
    ap.add_argument("--from-papers", action="store_true")
    ap.add_argument("--source", choices=["abs", "api"], default="abs")
    ap.add_argument("--interval", type=float, default=1.5)
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()

    ids = list(args.ids)
    if args.from_candidates:
        ids += [c["arxiv"] for c in json.loads((ROOT / "data/cache/awesome-candidates.json").read_text()) if c.get("arxiv")]
    if args.from_jsonl:
        ids += [json.loads(l).get("arxiv") for l in args.from_jsonl.read_text().splitlines() if l.strip()]
    if args.from_papers:
        ids += [yaml.safe_load(f.read_text()).get("arxiv") for f in (ROOT / "data/papers").glob("*.yaml")]
    ids = sorted({i for i in ids if i})

    cache = load_cache()
    todo = ids if args.refresh else [i for i in ids if i not in cache]
    print(f"{len(ids)} ids requested, {len(todo)} to fetch via {args.source}")
    failed = []
    if args.source == "api":
        for k in range(0, len(todo), 40):
            chunk = todo[k:k + 40]
            got = fetch_api_batch(chunk)
            cache.update(got)
            failed += sorted(set(chunk) - set(got))
            save_cache(cache)
            time.sleep(max(args.interval, 4))
    else:
        for n, aid in enumerate(todo, 1):
            rec = fetch_abs(aid)
            if rec:
                cache[aid] = rec
            else:
                failed.append(aid)
            if n % 10 == 0 or n == len(todo):
                save_cache(cache)
                print(f"  {n}/{len(todo)}")
            time.sleep(args.interval)
    save_cache(cache)
    if failed:
        print(f"FAILED ({len(failed)}): {' '.join(failed)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
