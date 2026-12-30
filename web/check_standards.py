#!/usr/bin/env python3
"""Checks an AI agent's work against the rules in standards.json.

Claude Code runs this through hooks:
  SessionStart  records problems that were there before the agent started
  PreToolUse    refuses a Write or Edit that would add a new problem
  Stop          refuses "done" while files hold new problems, however they were made

Run by hand to check a whole project:  python3 check_standards.py --all
Exit code 2 means refused. Standard library only; Python 3.9 or later.
"""

from __future__ import annotations

import colorsys
import json
import os
import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
MARKUP = {".html", ".htm", ".vue", ".svelte"}
STYLES = {".css", ".scss", ".sass", ".less"}
SCRIPTS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
WRITING = {".md", ".mdx", ".txt"}
CHECKED = MARKUP | STYLES | SCRIPTS | WRITING
SKIP_DIRS = {"node_modules", ".git", ".claude", "dist", "build", ".next", "out", "coverage", "vendor", ".venv", "venv"}
SKIP_NAMES = {"claude.md", "agents.md", "readme.md", "license.md", "license.txt", "changelog.md", "requirements.txt", "robots.txt"}
MAX_BYTES = 2_000_000
MAX_STOP_REFUSALS = 5

NAMED = {
    "black": "#000000", "white": "#ffffff", "red": "#ff0000", "green": "#008000", "blue": "#0000ff",
    "yellow": "#ffff00", "gray": "#808080", "grey": "#808080", "silver": "#c0c0c0", "maroon": "#800000",
    "olive": "#808000", "lime": "#00ff00", "aqua": "#00ffff", "cyan": "#00ffff", "teal": "#008080",
    "navy": "#000080", "fuchsia": "#ff00ff", "magenta": "#ff00ff", "purple": "#800080", "orange": "#ffa500",
}
OTHER_NAMED = set(
    "aliceblue antiquewhite aquamarine azure beige bisque blanchedalmond blueviolet brown burlywood cadetblue "
    "chartreuse chocolate coral cornflowerblue cornsilk crimson darkblue darkcyan darkgoldenrod darkgray darkgreen "
    "darkgrey darkkhaki darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen darkslateblue "
    "darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue dimgray dimgrey dodgerblue firebrick "
    "floralwhite forestgreen gainsboro ghostwhite gold goldenrod greenyellow honeydew hotpink indianred indigo ivory "
    "khaki lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan lightgoldenrodyellow lightgray "
    "lightgreen lightgrey lightpink lightsalmon lightseagreen lightskyblue lightslategray lightslategrey lightsteelblue "
    "lightyellow limegreen linen mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen mediumslateblue "
    "mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream mistyrose moccasin navajowhite oldlace "
    "olivedrab orangered orchid palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum "
    "powderblue rebeccapurple rosybrown royalblue saddlebrown salmon sandybrown seagreen seashell sienna skyblue "
    "slateblue slategray slategrey snow springgreen steelblue tan thistle tomato turquoise violet wheat whitesmoke "
    "yellowgreen".split()
)
COLOR_PROP = re.compile(r"color|background|border|outline|fill|stroke|shadow|decoration|accent|caret|^--", re.I)
GENERIC_FONTS = {
    "serif", "sans-serif", "monospace", "cursive", "fantasy", "system-ui", "ui-serif", "ui-sans-serif",
    "ui-monospace", "ui-rounded", "math", "emoji", "inherit", "initial", "unset", "revert", "revert-layer",
}
KEYWORDS = {"inherit", "initial", "unset", "revert", "revert-layer"}
TW_NAMES = "slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose"
TW_PREFIX = "bg|text|border|ring|fill|stroke|from|via|to|outline|decoration|shadow|accent|caret|divide|placeholder"


# ---------- reading values ----------

def norm_hex(value: str) -> str:
    h = value.lower().lstrip("#")
    if len(h) in (3, 4):
        h = "".join(c * 2 for c in h)
    if len(h) == 8 and h.endswith("ff"):
        h = h[:6]
    return "#" + h


def func_to_hex(name: str, args: str) -> str | None:
    parts = [p for p in re.split(r"[\s,/]+", args.strip()) if p]
    try:
        def num(p: str, full: float) -> float:
            return float(p[:-1]) / 100 * full if p.endswith("%") else float(p)
        if len(parts) < 3:
            return None
        if name.startswith("rgb"):
            rgb = [num(p, 255) for p in parts[:3]]
        else:
            hue = float(re.sub(r"deg$", "", parts[0])) % 360 / 360
            rgb = [c * 255 for c in colorsys.hls_to_rgb(hue, float(parts[2].rstrip("%")) / 100, float(parts[1].rstrip("%")) / 100)]
        out = "#" + "".join(f"{max(0, min(255, round(c))):02x}" for c in rgb)
        alpha = num(parts[3], 1) if len(parts) > 3 else 1
        return out if alpha >= 1 else out + f"{max(0, round(alpha * 255)):02x}"
    except ValueError:
        return None


def colors_in(value: str) -> list[tuple[str, str]]:
    """(color as written, normalized hex or '' when it cannot be read)."""
    value = re.sub(r"url\([^)]*\)", " ", value, flags=re.I)
    found = []
    for name, args in re.findall(r"\b(rgba?|hsla?)\(([^()]*)\)", value, flags=re.I):
        if "var(" not in args:
            found.append((f"{name}({args})", func_to_hex(name.lower(), args) or ""))
    for m in re.finditer(r"\b(oklch|oklab|lch|lab|hwb|color-mix|color)\(", value, flags=re.I):
        found.append((m.group(1) + "()", ""))
    value = re.sub(r"[\w-]+\([^()]*\)", lambda m: m.group(0) if "#" in m.group(0) or "gradient" in m.group(0) else " ", value)
    for h in re.findall(r"#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})(?![\w-])", value, flags=re.I):
        found.append((h, norm_hex(h)))
    for word in re.findall(r"(?<![\w#.$@-])[a-z]+(?![\w(-])", value.lower()):
        if word in NAMED:
            found.append((word, NAMED[word]))
        elif word in OTHER_NAMED:
            found.append((word, ""))
    return found


def to_px(size: str) -> str:
    m = re.fullmatch(r"(\d*\.?\d+)(px|rem|pt)?", size.strip().lower())
    if not m:
        return size.strip().lower()
    n = float(m.group(1)) * {"rem": 16, "pt": 4 / 3}.get(m.group(2) or "px", 1)
    return f"{round(n, 2):g}px"


# ---------- splitting files into styles, code strings and words ----------

def split_file(suffix: str, text: str) -> tuple[list[tuple[str, str]], list[str], str]:
    """Returns (style declarations, class strings, words a reader sees)."""
    decls: list[tuple[str, str]] = []
    classes: list[str] = []
    words = ""

    def css(block: str) -> None:
        block = re.sub(r"/\*.*?\*/", " ", block, flags=re.S)
        if suffix in {".scss", ".sass", ".less"}:
            block = re.sub(r"(?m)(^|\s)//.*$", " ", block)
        for prop, value in re.findall(r"(?:^|[{;\n])\s*([\w$@-]+)\s*:\s*([^;{}]+)(?=[;}]|$)", block):
            decls.append(("--" + prop[1:] if prop[0] in "$@" else prop, value.strip()))

    def tags(markup: str) -> None:
        for tag in re.findall(r"<[a-zA-Z][^<>]*>", markup):
            for name, _, value in re.findall(r"([\w:@-]+)\s*=\s*([\"'])(.*?)\2", tag, flags=re.S):
                low = name.lower()
                if low == "style":
                    css(value)
                elif low in {"fill", "stroke", "bgcolor", "color", "stop-color"}:
                    decls.append((low, value))
                elif low in {"class", "classname"}:
                    classes.append(value)

    def script(code: str) -> None:
        code = re.sub(r"/\*.*?\*/", " ", code, flags=re.S)
        for prop, _, value in re.findall(r"([\w-]+)[\"']?\s*[:=]\s*([\"'`])((?:(?!\2)[^\n])*)\2", code):
            kebab = re.sub(r"([A-Z])", r"-\1", prop).lower()
            if kebab in {"class-name", "class"}:
                continue
            if COLOR_PROP.search(kebab) or kebab in {"font-family", "font-size", "font"}:
                decls.append((kebab, value))
            elif re.fullmatch(r"#(?:[0-9a-fA-F]{3,4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})", value) and kebab not in {"href", "id", "to"}:
                decls.append(("color", value))
        for n in re.findall(r"\bfontSize\s*:\s*(\d+(?:\.\d+)?)\b(?!\s*[\"'])", code):
            decls.append(("font-size", n + "px"))
        for _, value in re.findall(r"([\"'`])((?:(?!\1)[^\n])*)\1", code):
            classes.append(value)

    if suffix in STYLES:
        css(text)
    elif suffix in MARKUP:
        text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
        for block in re.findall(r"<style[^>]*>(.*?)</style>", text, flags=re.S | re.I):
            css(block)
        for block in re.findall(r"<script[^>]*>(.*?)</script>", text, flags=re.S | re.I):
            script(block)
        body = re.sub(r"<(style|script)[^>]*>.*?</\1>", " ", text, flags=re.S | re.I)
        tags(body)
        labels = " ".join(v for _, v in re.findall(r"(?:alt|title|placeholder|aria-label|content)\s*=\s*([\"'])(.*?)\1", body, flags=re.S))
        words = re.sub(r"<[^>]*>", " ", body)
        words = words + "\n" + labels
    elif suffix in SCRIPTS:
        script(text)
        tags(text)
        code = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
        code = re.sub(r"(?m)(^|\s)//.*$", " ", code)
        strings = [v for _, v in re.findall(r"([\"'`])((?:(?!\1)[^\n])*)\1", code)]
        words = "\n".join(strings + re.findall(r">([^<>{}]+)<", code))
    else:
        words = text
    return decls, classes, words


def visible_word_count(suffix: str, text: str) -> int:
    if suffix in MARKUP:
        text = re.sub(r"<!--.*?-->|<(style|script|head)[^>]*>.*?</\1>", " ", text, flags=re.S | re.I)
        text = re.sub(r"<[^>]*>", " ", text)
    return len(re.findall(r"[^\W_][\w'’-]*", text))


# ---------- the rules ----------

def has_phrase(phrase: str, words: str) -> bool:
    pattern = r"\s+".join(re.escape(p) for p in phrase.split())
    return bool(re.search(rf"(?<!\w){pattern}(?!\w)", words, flags=re.I))


def check_text(name: str, text: str, rules: dict) -> list[str]:
    path = Path(name)
    suffix = path.suffix.lower()
    if suffix not in CHECKED or path.name.lower() in SKIP_NAMES:
        return []
    decls, classes, words = split_file(suffix, text)
    problems: list[str] = []

    allowed = {norm_hex(c) for c in rules.get("allowedColors", [])}
    banned = {norm_hex(c) for c in rules.get("bannedColors", [])}
    used: list[tuple[str, str]] = []
    for prop, value in decls:
        if COLOR_PROP.search(prop):
            used += colors_in(value)
    for cls in classes:
        used += [(h, norm_hex(h)) for h in re.findall(r"-\[(#[0-9a-fA-F]{3,8})\]", cls)]
        used += [(c, NAMED[c.rsplit("-", 1)[1]]) for c in re.findall(rf"(?<![\w-])((?:{TW_PREFIX})-(?:white|black))(?![\w-])", cls)]
        if allowed:
            used += [(c, "") for c in re.findall(rf"(?<![\w-])((?:{TW_PREFIX})-(?:{TW_NAMES})-\d{{2,3}})(?![\w-])", cls)]
    for shown, value in used:
        base = value[:7]
        if value and (value in banned or base in banned):
            problems.append(f"Color {shown} is not allowed.")
        elif allowed and value not in allowed and base not in allowed:
            problems.append(f"Color {shown} is not an approved color. Use one of: {', '.join(rules['allowedColors'])}.")

    fonts = {f.lower() for f in rules.get("allowedFonts", [])}
    sizes = {to_px(s) for s in rules.get("allowedFontSizes", [])}
    for prop, value in decls:
        value = re.sub(r"\s*!important", "", value)
        family = value if prop == "font-family" else ""
        size = value if prop == "font-size" else ""
        if prop == "font":
            m = re.search(r"(?:^|\s)(\d*\.?\d+(?:px|rem|em|pt|%))(?:\s*/\s*[\w.%]+)?\s+(.+)$", value)
            if m:
                size, family = m.group(1), m.group(2)
        if fonts and family:
            for f in re.sub(r"var\([^()]*\)", "", family).split(","):
                f = f.strip().strip("\"'").strip()
                if f and "${" not in f and f.lower() not in GENERIC_FONTS and f.lower() not in fonts:
                    problems.append(f"Font {f} is not an approved font. Use one of: {', '.join(rules['allowedFonts'])}.")
        if sizes and size and "var(" not in size and "${" not in size and size.lower() not in KEYWORDS and to_px(size) not in sizes:
            problems.append(f"Text size {size} is not an approved size. Use one of: {', '.join(rules['allowedFontSizes'])}.")
    if sizes:
        for cls in classes:
            for s in re.findall(r"(?<![\w-])text-\[(\d*\.?\d+(?:px|rem))\]", cls):
                if to_px(s) not in sizes:
                    problems.append(f"Text size {s} is not an approved size. Use one of: {', '.join(rules['allowedFontSizes'])}.")

    for phrase in rules.get("bannedPhrases", []):
        if has_phrase(phrase, words):
            problems.append(f'The wording "{phrase}" is not allowed.')

    full_page = suffix in WRITING or (suffix in MARKUP and re.search(r"<html|<!doctype", text, flags=re.I))
    if full_page:
        for phrase in rules.get("requiredPhrases", []):
            if not has_phrase(phrase, words):
                problems.append(f'The required wording "{phrase}" is missing.')
        limit = rules.get("maxWords")
        if limit:
            count = visible_word_count(suffix, text)
            if count > limit:
                problems.append(f"The page is over the limit of {limit} words.")
    return problems


# ---------- running inside Claude Code ----------

def load_rules() -> dict:
    return json.loads((HERE / "standards.json").read_text(encoding="utf-8"))


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace") if path.stat().st_size <= MAX_BYTES else ""
    except OSError:
        return ""


def scan(root: Path, rules: dict) -> dict[str, list[str]]:
    found = {}
    for folder, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for file in files:
            path = Path(folder) / file
            if path.suffix.lower() in CHECKED:
                problems = check_text(str(path), read(path), rules)
                if problems:
                    found[path.relative_to(root).as_posix()] = problems
    return found


def added(new: list[str], old: list[str]) -> list[str]:
    return list(dict.fromkeys((Counter(new) - Counter(old)).elements()))


def refuse(lines: list[str]) -> int:
    print("Refused: this breaks the project standards. Fix every item, then try again.", file=sys.stderr)
    for line in lines[:40]:
        print(f"- {line}", file=sys.stderr)
    return 2


def before_save(event: dict, root: Path, rules: dict) -> int:
    data = event.get("tool_input", {})
    path = Path(data.get("file_path") or data.get("notebook_path") or "")
    protected = [HERE, root / ".claude" / "settings.json", root / ".claude" / "settings.local.json"]
    real = path.resolve()
    if any(real == p.resolve() or p.resolve() in real.parents for p in protected):
        return refuse([f"{path.name} holds the standards setup. Only a person may change it."])
    old = read(path) if path.is_file() else ""
    if "content" in data:
        new = data["content"]
    elif "old_string" in data:
        before, after = data["old_string"], data.get("new_string", "")
        new = after if not before else old.replace(before, after, -1 if data.get("replace_all") else 1)
    else:
        return 0
    problems = added(check_text(str(path), new, rules), check_text(str(path), old, rules) if old else [])
    return refuse([f"{path.name}: {p}" for p in problems]) if problems else 0


def main() -> int:
    rules = load_rules()
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or HERE.parent.parent).resolve()
    if "--all" in sys.argv:
        found = scan(root, rules)
        for name, problems in found.items():
            for problem in dict.fromkeys(problems):
                print(f"FAIL  {name}: {problem}")
        print("PASS" if not found else f"{len(found)} file(s) break the standards.")
        return 2 if found else 0

    event = json.load(sys.stdin)
    kind = event.get("hook_event_name")
    if kind == "PreToolUse":
        return before_save(event, root, rules)

    session = re.sub(r"[^\w-]", "", str(event.get("session_id", ""))) or "none"
    state_file = Path(tempfile.gettempdir()) / "standards-check" / f"{session}.json"
    if kind == "SessionStart" or not state_file.exists():
        if not state_file.exists():
            state_file.parent.mkdir(parents=True, exist_ok=True)
            state_file.write_text(json.dumps({"before": scan(root, rules), "refusals": 0}), encoding="utf-8")
        return 0
    if kind == "Stop":
        state = json.loads(state_file.read_text(encoding="utf-8"))
        lines = [
            f"{name}: {p}" for name, problems in scan(root, rules).items()
            for p in added(problems, state["before"].get(name, []))
        ]
        state["refusals"] = state["refusals"] + 1 if lines and event.get("stop_hook_active") else int(bool(lines))
        state_file.write_text(json.dumps(state), encoding="utf-8")
        if lines and state["refusals"] > MAX_STOP_REFUSALS:
            print(json.dumps({"systemMessage": "STANDARDS NOT MET. The agent could not fix: " + "; ".join(lines[:10])}))
            return 0
        if lines:
            return refuse(lines)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as error:  # a broken checker must block, not wave work through
        print(f"The standards checker could not run: {error}", file=sys.stderr)
        sys.exit(2)
