#!/usr/bin/env python3
"""Installs this standards kit into a project:  python3 install.py /path/to/project

Keeps what is already there: hooks are added to existing settings, and the
instructions go in a marked section of CLAUDE.md. Running it again updates them.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent
START, END = "<!-- standards:start -->", "<!-- standards:end -->"


def main() -> int:
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_dir():
        print("Usage: python3 install.py /path/to/project")
        return 1
    project = Path(sys.argv[1]).resolve()
    settings_file = project / ".claude" / "settings.json"
    settings = json.loads(settings_file.read_text(encoding="utf-8")) if settings_file.exists() else {}

    hooks = settings.setdefault("hooks", {})
    for event, groups in json.loads((KIT / "settings.json").read_text(encoding="utf-8"))["hooks"].items():
        kept = [g for g in hooks.get(event, []) if "check_standards.py" not in json.dumps(g)]
        hooks[event] = kept + groups

    checks = project / ".claude" / "checks"
    checks.mkdir(parents=True, exist_ok=True)
    for name in ("check_standards.py", "standards.json"):
        shutil.copyfile(KIT / name, checks / name)
    settings_file.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")

    section = f"{START}\n{(KIT / 'CLAUDE.md').read_text(encoding='utf-8').strip()}\n{END}"
    target = project / "CLAUDE.md"
    current = target.read_text(encoding="utf-8") if target.exists() else ""
    if START in current and END in current:
        current = re.sub(re.escape(START) + ".*?" + re.escape(END), lambda _: section, current, flags=re.S)
    else:
        current = (current.rstrip() + "\n\n" if current.strip() else "") + section + "\n"
    target.write_text(current, encoding="utf-8")

    print(f"Installed in {project}. Start a new Claude Code chat in this project to turn it on.")
    print("Files already in the project that break the standards:", flush=True)
    subprocess.run([sys.executable, str(checks / "check_standards.py"), "--all"], check=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
