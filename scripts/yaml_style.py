"""Edit atlas YAML without reformatting it: top-level keys whose value did not change keep their
original text verbatim; only changed or new keys are re-emitted.

    from yaml_style import write_preserving
    write_preserving(path, new_data)          # merges new_data into the file's current text

    python scripts/yaml_style.py --from-git HEAD data/papers/*.yaml
        re-applies each file's current content onto its HEAD text, so a bulk rewrite by
        yaml.safe_dump shrinks to the keys whose values actually changed.
"""
import re, subprocess, sys, pathlib
import yaml

_KEY = re.compile(r"^([A-Za-z_][\w-]*):(?:\s|$)")


def _blocks(text):
    """Split a YAML mapping document into (key, text) blocks; leading comments go with the first block."""
    out, cur, key = [], [], None
    for line in text.splitlines(keepends=True):
        m = _KEY.match(line)
        if m and (key is not None or cur and not all(l.startswith("#") or not l.strip() for l in cur)):
            out.append((key, "".join(cur))); cur = []
        if m:
            key = m.group(1)
        cur.append(line)
    if cur:
        out.append((key, "".join(cur)))
    return out


def _emit(k, v):
    s = yaml.safe_dump({k: v}, sort_keys=False, allow_unicode=True, width=110)
    if isinstance(v, dict) and k == "facets":  # house style: facet lists inline
        lines = ["facets:\n"]
        for fk, fv in v.items():
            if isinstance(fv, list):
                one = f"{fk}: " + yaml.safe_dump(fv, default_flow_style=True, allow_unicode=True, width=200).strip() + "\n"
            else:
                one = yaml.safe_dump({fk: fv}, allow_unicode=True, width=110, sort_keys=False)
            lines.append("".join("  " + l for l in one.splitlines(keepends=True)))
        s = "".join(lines)
    return s


def merged_text(old_text: str, new: dict) -> str:
    old = yaml.safe_load(old_text) or {}
    blocks = _blocks(old_text)
    head = "".join(t for k, t in blocks if k is None)
    by_key = {k: t for k, t in blocks if k is not None}
    parts = [head]
    for k, v in new.items():
        parts.append(by_key[k] if k in old and old[k] == v and k in by_key else _emit(k, v))
    out = "".join(parts)
    if not out.endswith("\n"):
        out += "\n"
    assert yaml.safe_load(out) == new, "merge changed the content"
    return out


def write_preserving(path, new: dict) -> None:
    p = pathlib.Path(path)
    p.write_text(merged_text(p.read_text(), new) if p.exists() else
                 yaml.safe_dump(new, sort_keys=False, allow_unicode=True, width=110))


if __name__ == "__main__":
    args = sys.argv[1:]
    ref = None
    if args[:1] == ["--from-git"]:
        ref, args = args[1], args[2:]
    for f in map(pathlib.Path, args):
        new = yaml.safe_load(f.read_text())
        base = subprocess.run(["git", "show", f"{ref}:{f}"], capture_output=True, text=True) if ref else None
        if base is not None and base.returncode != 0:  # renamed file: look up its old id
            red = yaml.safe_load(pathlib.Path("data/redirects.yaml").read_text()) or {}
            old = [a for a, b in red.items() if b == f.stem]
            if old:
                base = subprocess.run(["git", "show", f"{ref}:{f.parent}/{old[0]}.yaml"], capture_output=True, text=True)
        if base is None or base.returncode != 0:
            continue  # new file: keep as written
        try:
            out = merged_text(base.stdout, new)
        except Exception as e:  # keep the file as written; report it
            print(f"{f}: kept as written ({type(e).__name__}: {str(e)[:80]})"); continue
        if out != f.read_text():
            f.write_text(out)
