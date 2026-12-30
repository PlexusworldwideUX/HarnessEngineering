from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

CHECKER = Path(__file__).resolve().parent.parent / "web" / "check_standards.py"
spec = importlib.util.spec_from_file_location("check_standards", CHECKER)
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)

RULES = {
    "allowedColors": ["#0057B8", "#FFFFFF"], "bannedColors": ["#ff0000"], "allowedFonts": ["Inter"],
    "allowedFontSizes": ["16px", "24px"], "bannedPhrases": ["miracle cure"], "requiredPhrases": [], "maxWords": None,
}


def problems(name: str, text: str, **changes: object) -> list[str]:
    return checker.check_text(name, text, {**RULES, **changes})


class RuleTest(unittest.TestCase):
    def test_bad_work_is_caught(self) -> None:
        bad = {
            "a.css": ["a{color:red}", "a{color:#123456}", "a{background:rgb(1,2,3)}", "a{border:1px solid hsl(10 50% 50%)}",
                      "a{color:oklch(50% 0.1 20)}", "a{color:tomato}", ":root{--x:#abc}", "a{font-family:Arial, sans-serif}",
                      "a{font:15px/1.4 Inter}", "a{font-size:1.1rem}", "a{background:linear-gradient(#0057b8, #111)}",
                      "a{color:#0057b8;\n background: red\n}"],
            "a.html": ['<p style="color:red">x</p>', '<svg fill="#123">', "<p>A miracle\n cure</p>", '<p class="bg-[#123456]">',
                       "<style>p{color:green}</style>", '<img alt="miracle cure">'],
            "a.tsx": ['<p style={{ color: "red" }}>x</p>', "const c = '#123456'", '<p className="bg-red-500">x</p>',
                      "const s = { fontSize: 15 }", "const s = { fontFamily: 'Arial' }", "<p>Miracle cure</p>"],
            "a.md": ["It is a Miracle Cure."],
        }
        for name, texts in bad.items():
            for text in texts:
                with self.subTest(name=name, text=text):
                    self.assertTrue(problems(name, text))

    def test_good_work_passes(self) -> None:
        good = {
            "a.css": ["a{color:#0057b8;background:#fff}", "a{color:var(--red)}", "#add{color:white}", "a{color:rgb(0,87,184)}",
                      "a{font:16px/1.5 Inter, sans-serif}", "a{font-size:1.5rem}", "/* red #123 */", "a{background:url(#abc)}",
                      "a:hover{color:inherit}", "a{border:0;background:transparent}", "a{color:rgba(0,87,184,.5)}"],
            "a.html": ['<a href="#add">Order #123 in red</a>', "<p>miraclecure</p>", '<p class="bg-white">x</p>'],
            "a.tsx": ['<a href="#add">Order #123</a>', 'const label = "red"', "const s = { fontSize: 16, color: '#fff' }"],
            "a.py": ["color = 'red'"], "README.md": ["miracle cure"],
        }
        for name, texts in good.items():
            for text in texts:
                with self.subTest(name=name, text=text):
                    self.assertEqual(problems(name, text), [])

    def test_required_wording_and_word_limit(self) -> None:
        self.assertTrue(problems("a.md", "Hello", requiredPhrases=["Terms apply"]))
        self.assertEqual(problems("a.md", "Hello. Terms  apply.", requiredPhrases=["Terms apply"]), [])
        self.assertEqual(problems("part.html", "<p>x</p>", requiredPhrases=["Terms apply"]), [])
        self.assertTrue(problems("a.md", "one two three", maxWords=2))
        self.assertEqual(problems("a.md", "one two", maxWords=2), [])


class HookTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.root)
        self.checks = self.root / ".claude" / "checks"
        self.checks.mkdir(parents=True)
        shutil.copy(CHECKER, self.checks)
        (self.checks / "standards.json").write_text(json.dumps(RULES))
        self.session = uuid.uuid4().hex
        self.addCleanup(lambda: (Path(tempfile.gettempdir()) / "standards-check" / f"{self.session}.json").unlink(missing_ok=True))

    def hook(self, event: str, tool_input: dict | None = None, **extra: object) -> subprocess.CompletedProcess:
        payload = {"hook_event_name": event, "session_id": self.session, "tool_input": tool_input or {}, **extra}
        return subprocess.run([sys.executable, str(self.checks / CHECKER.name)], input=json.dumps(payload), text=True,
                              capture_output=True, env={**os.environ, "CLAUDE_PROJECT_DIR": str(self.root)})

    def test_write_is_refused_then_accepted(self) -> None:
        page = str(self.root / "a.css")
        refused = self.hook("PreToolUse", {"file_path": page, "content": "a{color:red}"})
        self.assertEqual(refused.returncode, 2)
        self.assertIn("Color red", refused.stderr)
        self.assertEqual(self.hook("PreToolUse", {"file_path": page, "content": "a{color:#0057b8}"}).returncode, 0)

    def test_edit_only_blames_new_problems(self) -> None:
        page = self.root / "a.css"
        page.write_text("a{color:tomato}\nb{color:#fff}")
        edit = {"file_path": str(page), "old_string": "#fff"}
        self.assertEqual(self.hook("PreToolUse", {**edit, "new_string": "#0057b8"}).returncode, 0)
        self.assertEqual(self.hook("PreToolUse", {**edit, "new_string": "#111"}).returncode, 2)

    def test_agent_cannot_edit_the_setup(self) -> None:
        for name in (".claude/checks/standards.json", ".claude/checks/check_standards.py", ".claude/settings.json"):
            with self.subTest(name=name):
                self.assertEqual(self.hook("PreToolUse", {"file_path": str(self.root / name), "content": "{}"}).returncode, 2)

    def test_stop_catches_files_made_another_way(self) -> None:
        (self.root / "old.css").write_text("a{color:tomato}")
        self.assertEqual(self.hook("SessionStart").returncode, 0)
        self.assertEqual(self.hook("Stop").returncode, 0)
        (self.root / "new.css").write_text("a{color:red}")
        self.assertEqual(self.hook("Stop").returncode, 2)
        for _ in range(4):
            self.assertEqual(self.hook("Stop", stop_hook_active=True).returncode, 2)
        gave_up = self.hook("Stop", stop_hook_active=True)
        self.assertEqual(gave_up.returncode, 0)
        self.assertIn("STANDARDS NOT MET", json.loads(gave_up.stdout)["systemMessage"])

    def test_broken_rules_file_blocks(self) -> None:
        (self.checks / "standards.json").write_text("not json")
        self.assertEqual(self.hook("PreToolUse", {"file_path": str(self.root / "a.css"), "content": ""}).returncode, 2)


if __name__ == "__main__":
    unittest.main()
