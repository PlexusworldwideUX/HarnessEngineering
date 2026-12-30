"""Static site builder: publishes the harness wizard and every lab's results.

The app in ``web/`` is the front page. The labs run at build time and their
results are written as HTML and JSON, listed at ``/labs``.

Used as the Vercel build command: ``python3 -m harnesslab.site``.
"""

from __future__ import annotations

import json
import shutil
import sys
from html import escape
from pathlib import Path

from .core import LabResult
from .labs import run_all_labs

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"

SITE_TITLE = "Harness Engineering Design Patterns"
SITE_DESCRIPTION = (
    "Runnable companion labs for Harness Engineering: Design Patterns for "
    "Securing Long-Horizon Multi-Agent AI Systems."
)

STYLE = """
:root { color-scheme: light dark; }
body { font: 16px/1.55 system-ui, sans-serif; max-width: 60rem; margin: 0 auto; padding: 2rem 1rem; }
h1 { line-height: 1.2; }
li { margin-bottom: .75rem; overflow-wrap: anywhere; }
pre { overflow-x: auto; padding: 1rem; border: 1px solid #8886; border-radius: 6px; font-size: .85rem; }
"""


def _page(title: str, body: str) -> str:
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{escape(title)}</title>\n<style>{STYLE}</style>\n</head>\n"
        f"<body>\n{body}\n</body>\n</html>\n"
    )


def _status(result: LabResult) -> str:
    return f"{'PASS' if result.passed else 'FAIL'} score={result.score:.3f}"


def render_index(results: list[LabResult]) -> str:
    items = "\n".join(
        f'<li><a href="/{r.chapter}">{escape(r.chapter)}: {escape(r.title)}</a><br>'
        f"{_status(r)}<br>{escape(r.summary)}</li>"
        for r in results
    )
    return _page(
        SITE_TITLE,
        f"<h1>{escape(SITE_TITLE)}</h1>\n<p>{escape(SITE_DESCRIPTION)}</p>\n"
        f'<ul>\n{items}\n</ul>\n<p><a href="/results.json">results.json</a></p>',
    )


def render_chapter(result: LabResult) -> str:
    data = result.to_dict()
    decisions = "\n".join(
        f"<li><strong>{escape(d['decision'])}</strong>: {escape(d['reason'])}"
        f"<br><small>{escape(', '.join(d['controls']))}</small></li>"
        for d in data["decisions"]
    )
    artifacts = escape(json.dumps(data["artifacts"], indent=2, sort_keys=True))
    return _page(
        f"{result.chapter}: {result.title}",
        f'<p><a href="/labs">{escape(SITE_TITLE)}</a></p>\n'
        f"<h1>{escape(result.chapter)}: {escape(result.title)}</h1>\n"
        f"<p>{_status(result)}</p>\n<p>{escape(result.summary)}</p>\n"
        f"<h2>Decisions</h2>\n<ul>\n{decisions}\n</ul>\n"
        f"<h2>Artifacts</h2>\n<pre>{artifacts}</pre>\n"
        f'<p><a href="/{result.chapter}.json">{result.chapter}.json</a></p>',
    )


def build(output: Path) -> list[LabResult]:
    results = run_all_labs()

    def write(name: str, text: str) -> None:
        (output / name).write_text(text, encoding="utf-8")

    def dump(value: object) -> str:
        return json.dumps(value, indent=2, sort_keys=True) + "\n"

    shutil.copytree(WEB, output, dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copyfile(ROOT / "api" / "analysis-instruction.txt", output / "analysis-instruction.txt")
    write("labs.html", render_index(results))
    write("results.json", dump([r.to_dict() for r in results]))
    for result in results:
        write(f"{result.chapter}.html", render_chapter(result))
        write(f"{result.chapter}.json", dump(result.to_dict()))
    return results


def main() -> int:
    results = build(Path("public"))
    print(f"Wrote {len(results)} labs to public/")
    # A failing lab fails the build, so a broken control is never deployed.
    return 0 if all(result.passed for result in results) else 1


if __name__ == "__main__":
    sys.exit(main())
