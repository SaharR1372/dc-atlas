"""
Fetch what the atlas may write from (D004): a candidate's full text, or its arXiv metadata.

Full text, in order of preference: arXiv's HTML rendering (arxiv.org/html/<id>), then the PDF
through pypdf, then the abstract alone. `Source.depth` says which one was used and becomes the
entry's `status.depth`.

Metadata (title, authors, first-version date, abstract, comment, journal_ref) comes only from the
arXiv API (export.arxiv.org), whose metadata is CC0: that is the only abstract the atlas copies.
"""
from __future__ import annotations

import html
import io
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from html.parser import HTMLParser

import requests

HEADERS = {"User-Agent": "dc-atlas-weekly-update/1.0 (research atlas curation)"}
ARXIV_API = "https://export.arxiv.org/api/query"
ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
MIN_INTERVAL = 3.0      # arXiv asks for ~3 s between requests
_last = 0.0

# Long papers are kept whole up to this size (roughly 75k tokens); beyond it the appendix is cut,
# and the cut is stated in the text every model sees.
MAX_CHARS = 300_000


@dataclass
class Source:
    text: str
    depth: str          # "full-text" or "abstract"
    origin: str         # URL the text came from
    truncated: bool = False


class _TextExtractor(HTMLParser):
    SKIP = {"script", "style", "nav", "header", "footer", "math", "svg", "button"}

    def __init__(self):
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag == "math" and not self._skip:
            alt = dict(attrs).get("alttext")
            if alt:
                self.parts.append(f" ${alt}$ ")
        if tag in self.SKIP:
            self._skip += 1
        elif tag in ("p", "div", "section", "h1", "h2", "h3", "h4", "li", "tr", "br", "figcaption"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


class SourceUnavailable(RuntimeError):
    """A source answered 429 (rate limit): it is treated as unavailable for the rest of this run."""


# Hosts that answered 429 in this process. No stage retries a 429 or sleeps on it: the source is
# skipped until the next run.
limited: set[str] = set()


def host_of(url: str) -> str:
    return url.split("/")[2] if "://" in url else url


def get(url: str, params: dict | None = None, timeout: int = 60, polite: bool = True,
        tries: int = 2) -> requests.Response | None:
    """GET with arXiv-style throttling. None on failure. A 429 marks the host unavailable for this run
    (no retry, no back-off); a network error or 5xx is retried once after a short pause."""
    global _last
    host = host_of(url)
    if host in limited:
        return None
    for i in range(tries):
        if polite:
            wait = MIN_INTERVAL - (time.monotonic() - _last)
            if wait > 0:
                time.sleep(wait)
            _last = time.monotonic()
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
        except requests.RequestException:
            time.sleep(3)
            continue
        if r.status_code == 429:
            limited.add(host)
            print(f"  {host} answered 429: treated as unavailable for the rest of this run")
            return None
        if r.status_code in (500, 502, 503, 504):
            time.sleep(3)
            continue
        return r
    return None


def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(s or "")).strip()


def parse_atom(xml_text: str) -> list[dict]:
    """Entries of an arXiv API Atom feed as metadata dicts (the data/cache/arxiv.json shape)."""
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    out = []
    for e in root.findall("a:entry", ATOM):
        m = re.search(r"abs/(\d{4}\.\d{4,5})(v\d+)?", e.findtext("a:id", default="", namespaces=ATOM))
        title = _clean(e.findtext("a:title", default="", namespaces=ATOM))
        if not m or not title or title.lower() == "error":
            continue
        out.append({
            "arxiv": m.group(1),
            "latest_version": m.group(2) or "",
            "title": title,
            "authors": [_clean(a.findtext("a:name", default="", namespaces=ATOM))
                        for a in e.findall("a:author", ATOM)],
            "published": (e.findtext("a:published", default="", namespaces=ATOM) or "")[:10],
            "abstract": _clean(e.findtext("a:summary", default="", namespaces=ATOM)),
            "comment": _clean(e.findtext("arxiv:comment", default="", namespaces=ATOM)),
            "journal_ref": _clean(e.findtext("arxiv:journal_ref", default="", namespaces=ATOM)),
            "categories": [c.get("term", "") for c in e.findall("a:category", ATOM)],
            "fetched_on": time.strftime("%Y-%m-%d"),
            "fetched_from": "arxiv-api",
        })
    return out


def arxiv_meta(ids: list[str]) -> dict[str, dict]:
    """Metadata for arXiv ids, 50 per request."""
    out: dict[str, dict] = {}
    ids = sorted({i for i in ids if i})
    for k in range(0, len(ids), 50):
        chunk = ids[k:k + 50]
        r = get(ARXIV_API, {"id_list": ",".join(chunk), "max_results": len(chunk)})
        if r is None or r.status_code != 200:
            continue
        for rec in parse_atom(r.text):
            out[rec["arxiv"]] = rec
    return out


def arxiv_by_title(title: str) -> dict | None:
    """The arXiv record whose title matches `title` exactly (after normalization), if any."""
    q = re.sub(r"[^A-Za-z0-9 ]+", " ", title).strip()
    if not q:
        return None
    r = get(ARXIV_API, {"search_query": f'ti:"{q}"', "max_results": 5})
    if r is None or r.status_code != 200:
        return None
    want = re.sub(r"[^a-z0-9]", "", title.lower())
    for rec in parse_atom(r.text):
        if re.sub(r"[^a-z0-9]", "", rec["title"].lower()) == want:
            return rec
    return None


def _html_text(arxiv: str) -> str | None:
    resp = get(f"https://arxiv.org/html/{arxiv}")
    if resp is None or resp.status_code != 200 or "ltx_document" not in resp.text:
        return None
    p = _TextExtractor()
    p.feed(resp.text)
    text = html.unescape("".join(p.parts))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return text if len(text) > 5000 else None


def _pdf_text(arxiv: str) -> str | None:
    try:
        from pypdf import PdfReader
    except ImportError:
        return None
    resp = get(f"https://arxiv.org/pdf/{arxiv}", timeout=120)
    if resp is None or resp.status_code != 200 or not resp.content.startswith(b"%PDF"):
        return None
    try:
        reader = PdfReader(io.BytesIO(resp.content))
        text = "\n".join((page.extract_text() or "") for page in reader.pages)
    except Exception:  # noqa: BLE001 - malformed PDFs are common; fall back to the abstract
        return None
    text = re.sub(r"[ \t]+", " ", text).strip()
    return text if len(text) > 5000 else None


def fetch(arxiv: str, abstract: str) -> Source:
    """Full text, else the abstract. Raises SourceUnavailable when arXiv rate-limits us, so a paper is
    never written from its abstract just because arXiv was busy: it waits for the next run."""
    for getter, label in ((_html_text, "html"), (_pdf_text, "pdf")):
        text = getter(arxiv)
        if "arxiv.org" in limited:
            raise SourceUnavailable("arxiv.org rate limit")
        if text:
            truncated = len(text) > MAX_CHARS
            if truncated:
                text = text[:MAX_CHARS] + "\n\n[TEXT CUT HERE: the remainder of the paper was not provided.]"
            return Source(text=text, depth="full-text", origin=f"https://arxiv.org/{label}/{arxiv}",
                          truncated=truncated)
    return Source(text=abstract, depth="abstract", origin=f"https://arxiv.org/abs/{arxiv}")
