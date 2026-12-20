#!/usr/bin/env python3
"""Build app/index.html from src/. One file per concern in src/js, joined in name order.

  python3 build.py          write app/index.html
  python3 build.py --check  fail if app/index.html is not what src/ builds

The standard text is taken from standard/SKILL.md (frontmatter dropped), so the
app can never carry a different standard from the repo. The app's own docs
(SPEC.md, spec/, BACKLOG.md, DEVELOPING.md) are embedded the same way.
"""

import json
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent
SRC = HERE / "src"


def standard_text():
    t = (HERE / "standard" / "SKILL.md").read_text()
    if t.startswith("---"):
        t = t.split("\n---\n", 1)[1].lstrip("\n")
    return json.dumps(t).replace("<", "\\u003c")


DOC_FILES = ("SPEC.md", "spec/*.md", "BACKLOG.md", "DEVELOPING.md")


def app_docs():
    """The app's own spec, to-do list and developer notes, embedded so the app shows them."""
    docs = []
    for pattern in DOC_FILES:
        for p in sorted(HERE.glob(pattern)):
            docs.append({"path": str(p.relative_to(HERE)), "text": p.read_text()})
    return json.dumps(docs).replace("<", "\\u003c")


def build():
    js = "\n".join(
        p.read_text().rstrip("\n") for p in sorted((SRC / "js").glob("*.js"))
    )
    shell = (SRC / "shell.html").read_text()
    for mark in ("/*@CSS@*/", "<!--@STANDARD@-->", "<!--@DOCS@-->", "/*@JS@*/"):
        assert shell.count(mark) == 1, f"shell.html must hold {mark} once"
    out = shell.replace("/*@CSS@*/", (SRC / "styles.css").read_text(), 1)
    out = out.replace(
        "<!--@STANDARD@-->",
        '<script type="application/json" id="standard-text">'
        + standard_text()
        + "</script>",
        1,
    )
    out = out.replace(
        "<!--@DOCS@-->",
        '<script type="application/json" id="app-docs">' + app_docs() + "</script>",
        1,
    )
    return out.replace("/*@JS@*/", js, 1)


def main():
    out, target = build(), HERE / "app" / "index.html"
    if "--check" in sys.argv:
        if not target.exists() or target.read_text() != out:
            sys.exit(
                "app/index.html is out of date: run python3 build.py and commit the result."
            )
        print("app/index.html matches src/")
        return
    target.parent.mkdir(exist_ok=True)
    target.write_text(out)
    print(f"wrote {target.relative_to(HERE)} ({len(out.encode())} bytes)")


if __name__ == "__main__":
    main()
