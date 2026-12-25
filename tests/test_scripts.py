"""Tests for the deterministic pipeline scripts. Run: .venv/bin/python -m pytest"""
import importlib.util
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_harvest_parses_items_and_sections():
    h = load("harvest_awesome")
    readme = """## Main
### Gradient/Trajectory Matching Surrogate Objective
+ [Dataset Distillation by Matching Training Trajectories](https://arxiv.org/abs/2203.11932) (George Cazenavette et al., CVPR 2022) [:octocat:](https://github.com/x/y) [:book:](./c.txt)
### Multimodal Distillation
+ [Asynchronous Matching](https://openreview.net/forum?id=7SgSMKM2KF) (Ding Qi et al., ICLR 2026) [:book:](./c.txt)
## Media Coverage
+ [Not a paper](https://twitter.com/x) (someone, 2022)
"""
    recs = h.parse(readme)
    assert len(recs) == 2
    assert recs[0]["arxiv"] == "2203.11932"
    assert recs[0]["venue_listed"] == "CVPR 2022"
    assert recs[0]["code"] == "https://github.com/x/y"
    assert "Gradient/Trajectory" in recs[0]["section"]
    assert recs[1]["arxiv"] is None and recs[1]["year_listed"] == 2026


def test_triage_venue_status():
    t = load("triage")
    assert t.venue_of("CVPR 2024 Workshop", 2024)["status"] == "workshop"
    assert t.venue_of("TPAMI 2023", 2023)["status"] == "journal"
    assert t.venue_of("NeurIPS 2025", 2025)["status"] == "conference"
    assert t.venue_of("2023", 2023) == {"name": "arXiv 2023", "status": "preprint"}


def test_overrides_parse_and_ids_are_unique():
    o = yaml.safe_load((ROOT / "data" / "id_overrides.yaml").read_text())
    ids = [v[0] for v in o["arxiv"].values()] + [v[0] for v in o["url"].values()]
    assert len(ids) == len(set(ids))


def test_validator_accepts_current_data_without_errors():
    v = load("validate")
    errors, _warnings, stats = v.run()
    assert stats["families"] >= 10 and stats["settings"] >= 10
    assert errors == [], errors[:5]


def test_validator_flags_embargoed_and_nonarxiv_abstracts(tmp_path):
    v = load("validate")
    data = tmp_path / "data"
    for d in ("papers", "families", "settings", "problems"):
        (data / d).mkdir(parents=True)
    (data / "paradigms.yaml").write_text((ROOT / "data" / "paradigms.yaml").read_text())
    paper = {
        "id": "x-2026", "type": "paper", "title": "Embargoed Example Title for Something",
        "date": "2026-01", "venue": {"name": "preprint", "status": "preprint"}, "authors": ["A"],
        "kind": "method", "settings": ["vision-language"], "families": [], "tier": "catalogued",
        "status": {"verified": True, "depth": "abstract"}, "summary": "A summary long enough to pass.",
        "abstract": "copied from a proceedings page", "arxiv": None,
    }
    (data / "papers" / "x-2026.yaml").write_text(yaml.safe_dump(paper))
    errors, _, _ = v.run(data_dir=data, root=tmp_path, embargo=["embargoed example title"])
    assert any("embargoed" in e for e in errors)
    assert any("only come from arXiv" in e for e in errors)


def test_yaml_style_keeps_unchanged_keys_verbatim():
    from yaml_style import merged_text
    old = "id: x\n# a comment\ntitle: A long\n  wrapped title\nfacets:\n  scale: [a, b]\ntier: notable\n"
    new = {"id": "x", "title": "A long wrapped title", "facets": {"scale": ["a"]}, "tier": "core", "admit": True}
    out = merged_text(old, new)
    assert "title: A long\n  wrapped title\n" in out          # unchanged key: original text kept
    assert "  scale: [a]\n" in out and "tier: core\n" in out  # changed keys re-emitted in house style
    import yaml
    assert yaml.safe_load(out) == new


def test_html_spaces_flags_glued_inline_elements_only_in_prose():
    c = load("check_html_spaces")
    assert c.scan('<p>curated by<a href="/x">Name</a>, PhD</p>')
    assert c.scan('<p>the <a href="/x">Awesome list</a>list</p>')
    assert c.scan("<p>plain YAML in<code>data/</code>; more</p>")
    assert not c.scan('<p>curated by <a href="/x">Name</a> and <strong>more</strong>.</p>')
    assert not c.scan('<p>(<a href="/x">link</a>)</p>')
    # Not prose: svg, script, style, pre, and the inside of code.
    assert not c.scan('<svg><text>a<a href="#">b</a>c</text></svg><script>x="a<a>b"</script>')
    assert not c.scan("<pre>x<code>y</code>z</pre><p>see <code>a<em>b</em>c</code> here</p>")
    assert not c.scan('<p><a title="a.<a>b" href="/x">ok</a></p>')


def test_embargo_ignores_dashes_and_case():
    """A title on the private embargo list blocks the paper even if dashes or capitals differ."""
    import validate
    errors, _, _ = validate.run(embargo=["paired image–text modes"])   # en dash; the record has a hyphen
    assert any("cm2-2026" in e and "embargoed" in e for e in errors)
    errors, _, _ = validate.run(embargo=[])
    assert not any("embargoed" in e for e in errors)
