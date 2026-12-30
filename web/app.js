"use strict";

const LISTS = ["allowedColors", "bannedColors", "allowedFonts", "allowedFontSizes", "bannedPhrases", "requiredPhrases"];
const HEX = /#(?:[0-9a-f]{8}|[0-9a-f]{6}|[0-9a-f]{3,4})(?![\w-])/gi;
const QUOTED = /"([^"]+)"|“([^”]+)”/g;

// ---------- sorting plain-language standards into rules ----------

function sortStandards(text) {
  const rules = { maxWords: "", guidance: [] };
  for (const key of LISTS) rules[key] = [];
  const quotes = (s) => [...s.matchAll(QUOTED)].map((m) => (m[1] || m[2]).trim());
  const add = (key, values) => {
    for (const v of values) if (!rules[key].some((x) => x.toLowerCase() === v.toLowerCase())) rules[key].push(v);
    return values.length > 0;
  };

  for (const raw of text.split(/\r?\n/)) {
    const line = raw.replace(/^\s*(?:[-*•]|\d+[.)])\s+/, "").trim();
    if (!line || /^#{1,6}\s/.test(line) || /^[{}\[\]();,]+$/.test(line)) continue;
    let checked = false;

    // Split "never X, use Y instead" into the part that is banned and the part that is wanted.
    let banned = "", wanted = line;
    const no = line.match(/\b(?:never|don['’]t|do not|avoid|no(?! more than)|not allowed|banned|forbidden|must not)\b(?:\s+(?:use|say|write|include))?/i);
    if (no) {
      const before = line.slice(0, no.index), after = line.slice(no.index + no[0].length);
      const turn = after.search(/\b(?:use|say|write|but|instead|rather)\b/i);
      banned = turn < 0 ? after : after.slice(0, turn);
      wanted = turn < 0 ? before : before + after.slice(turn);
      if (!banned.match(HEX) && !quotes(banned).length) [banned, wanted] = [before, turn < 0 ? "" : after.slice(turn)];
    }

    checked = add("bannedColors", banned.match(HEX) || []) || checked;
    checked = add("bannedPhrases", quotes(banned)) || checked;
    checked = add("allowedColors", wanted.match(HEX) || []) || checked;
    if (!no && /\b(?:include|includes|contain|contains|must have|must say|add)\b/i.test(line)) {
      checked = add("requiredPhrases", quotes(line)) || checked;
    }

    const words = line.match(/\b(?:max(?:imum)?(?: of)?|under|at most|up to|no more than|limit(?: of)?|fewer than|less than)\s*:?\s*(\d[\d,]*)\s*words?\b/i)
      || line.match(/\b(\d[\d,]*)\s*words?\s+(?:max(?:imum)?|or (?:less|fewer))\b/i);
    if (words) { rules.maxWords = words[1].replace(/,/g, ""); checked = true; }

    if (!no && /\bsizes?\b/i.test(line) && !/\b(?:at least|min(?:imum)?|max(?:imum)?|between|or (?:larger|smaller)|spacing|padding|radius|icon|image)\b/i.test(line)) {
      checked = add("allowedFontSizes", line.match(/\b\d*\.?\d+(?:px|rem)\b/gi) || []) || checked;
    }

    const font = !no && line.match(/\b(?:fonts?|typefaces?|font[- ]famil(?:y|ies))\b(?!\s*-?\s*(?:size|weight))\s*(?::|=|is|are|must be|should be)\s*(.+)$/i)
      || !no && line.match(/^(?:only\s+)?use\s+(?:only\s+)?(?:the\s+)?(.+?)\s+(?:as (?:the|our) )?(?:fonts?|typefaces?)\b/i);
    if (font) {
      const names = font[1].replace(/\bfor [^,]+/gi, "").split(/,|\band\b|&|\bor\b/)
        .map((n) => n.replace(/["'“”.;]/g, "").trim()).filter((n) => /^[A-Z][\w-]*(?: [A-Z0-9][\w-]*)*$/.test(n));
      checked = add("allowedFonts", names) || checked;
    }

    if (!checked) rules.guidance.push(line);
  }
  return rules;
}

// ---------- form ----------

const $ = (id) => document.getElementById(id);
const lines = (id) => [...new Set($(id).value.split(/\r?\n/).map((s) => s.trim()).filter(Boolean))];

function readForm() {
  const rules = {};
  for (const key of LISTS) rules[key] = lines(key);
  rules.maxWords = $("maxWords").value ? Number($("maxWords").value) : null;
  return { rules, guidance: lines("guidance"), name: $("project").value.trim() };
}

function findMistakes({ rules, guidance }) {
  const mistakes = [];
  const hex = /^#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})$/i;
  for (const key of ["allowedColors", "bannedColors"]) {
    for (const c of rules[key]) if (!hex.test(c)) mistakes.push(`"${c}" is not a hex color, such as #1A2B3C.`);
  }
  for (const s of rules.allowedFontSizes) if (!/^\d*\.?\d+(px|rem)$/i.test(s)) mistakes.push(`"${s}" is not a text size in px or rem.`);
  for (const c of rules.allowedColors) if (rules.bannedColors.some((b) => b.toLowerCase() === c.toLowerCase())) mistakes.push(`${c} is both approved and not allowed.`);
  if (rules.maxWords !== null && !(Number.isInteger(rules.maxWords) && rules.maxWords > 0)) mistakes.push("Most words on a page must be a whole number above 0.");
  if (!LISTS.some((k) => rules[k].length) && !rules.maxWords && !guidance.length) mistakes.push("Enter at least one standard.");
  return mistakes;
}

// ---------- making the files ----------

function instructions({ rules, guidance, name }) {
  const out = [`# ${name || "Project"} standards`, "", "Follow these standards in all work on this project."];
  const section = (title, items) => { if (items.length) out.push("", `## ${title}`, "", ...items.map((i) => `- ${i}`)); };
  const checked = [];
  if (rules.allowedColors.length) checked.push(`Use only these colors: ${rules.allowedColors.join(", ")}`);
  if (rules.bannedColors.length) checked.push(`Never use these colors: ${rules.bannedColors.join(", ")}`);
  if (rules.allowedFonts.length) checked.push(`Use only these fonts: ${rules.allowedFonts.join(", ")}`);
  if (rules.allowedFontSizes.length) checked.push(`Use only these text sizes: ${rules.allowedFontSizes.join(", ")}`);
  for (const p of rules.bannedPhrases) checked.push(`Never use the wording "${p}"`);
  for (const p of rules.requiredPhrases) checked.push(`Every page must include the wording "${p}"`);
  if (rules.maxWords) checked.push(`No page may have more than ${rules.maxWords} words`);
  section("Checked automatically", checked);
  if (checked.length) out.push("", "A program checks these when you save a file and when you finish. If it refuses, fix what it lists. Do not work around it or change the files in `.claude/checks`.");
  section("Also follow", guidance);
  return out.join("\n") + "\n";
}

function hookSettings() {
  const run = [{ type: "command", command: 'python3 "$CLAUDE_PROJECT_DIR"/.claude/checks/check_standards.py || exit 2' }];
  return JSON.stringify({ hooks: {
    SessionStart: [{ hooks: run }],
    PreToolUse: [{ matcher: "Write|Edit", hooks: run }],
    Stop: [{ hooks: run }],
  } }, null, 2) + "\n";
}

const slug = (name) => (name.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || "project") + "-standards";

function installMessage(name) {
  return `Install the standards kit I downloaded. Find ${slug(name)}.zip (or the unzipped ${slug(name)} folder) in my Downloads folder. ` +
    "Unzip it outside this project if needed, read install.py, then run it with python3 and this project's folder as the argument. " +
    "Do not change the kit's files. When it finishes, tell me in plain words what was installed and which existing files break the standards. Do not fix those files yet.";
}

let parts = null; // the two fixed programs every download includes
const loaded = Promise.all(["check_standards.py", "install.py"].map(async (f) => {
  const r = await fetch("/" + f);
  if (!r.ok) throw new Error(f);
  return r.text();
})).then(([checker, installer]) => { parts = { checker, installer }; });

function makeFiles(form) {
  return {
    "CLAUDE.md": instructions(form),
    "standards.json": JSON.stringify(form.rules, null, 2) + "\n",
    "settings.json": hookSettings(),
    "check_standards.py": parts.checker,
    "install.py": parts.installer,
  };
}

function crc32(bytes) {
  let crc = -1;
  for (const b of bytes) {
    crc ^= b;
    for (let i = 0; i < 8; i++) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
  }
  return (crc ^ -1) >>> 0;
}

function zip(folder, files) {
  const enc = new TextEncoder(), body = [], index = [];
  let offset = 0, indexSize = 0;
  const pack = (fields) => {
    const view = new DataView(new ArrayBuffer(fields.reduce((n, [size]) => n + size, 0)));
    let at = 0;
    for (const [size, value] of fields) { size === 2 ? view.setUint16(at, value, true) : view.setUint32(at, value, true); at += size; }
    return new Uint8Array(view.buffer);
  };
  const entries = Object.entries(files);
  for (const [name, text] of entries) {
    const path = enc.encode(`${folder}/${name}`), data = enc.encode(text);
    // flags (UTF-8 names), no compression, fixed date 2026-01-01, checksum, sizes
    const common = [[2, 20], [2, 0x800], [2, 0], [2, 0], [2, 0x5c21], [4, crc32(data)], [4, data.length], [4, data.length], [2, path.length], [2, 0]];
    const head = pack([[4, 0x04034b50], ...common]);
    const entry = pack([[4, 0x02014b50], [2, 20], ...common, [2, 0], [2, 0], [2, 0], [4, 0], [4, offset]]);
    body.push(head, path, data);
    index.push(entry, path);
    offset += head.length + path.length + data.length;
    indexSize += entry.length + path.length;
  }
  const end = pack([[4, 0x06054b50], [2, 0], [2, 0], [2, entries.length], [2, entries.length], [4, indexSize], [4, offset], [2, 0]]);
  return new Blob([...body, ...index, end], { type: "application/zip" });
}

// ---------- page ----------

let shown = "CLAUDE.md";

function refresh() {
  $("swatches").replaceChildren(...lines("allowedColors").filter((c) => CSS.supports("color", c)).map((c) => {
    const s = document.createElement("span");
    s.style.background = c;
    return s;
  }));
  $("problem").textContent = "";
  $("done").textContent = "";
  if (!parts) return;
  const files = makeFiles(readForm());
  $("tabs").replaceChildren(...Object.keys(files).map((name) => {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = name;
    b.setAttribute("aria-pressed", String(name === shown));
    b.addEventListener("click", () => {
      shown = name;
      refresh();
      [...$("tabs").children].find((x) => x.textContent === name).focus();
    });
    return b;
  }));
  $("preview").textContent = files[shown];
}

function valid() {
  const mistakes = parts ? findMistakes(readForm()) : ["The page did not load fully. Reload it and try again."];
  $("problem").textContent = mistakes.join("\n");
  return mistakes.length === 0;
}

$("sort").addEventListener("click", () => {
  const sorted = sortStandards($("source").value);
  for (const key of LISTS) $(key).value = sorted[key].join("\n");
  $("maxWords").value = sorted.maxWords;
  $("guidance").value = sorted.guidance.join("\n");
  const count = LISTS.reduce((n, k) => n + sorted[k].length, 0) + (sorted.maxWords ? 1 : 0);
  refresh();
  $("sorted").textContent = $("source").value.trim()
    ? `${count} checked, ${sorted.guidance.length} told to the agent only. Look them over below and correct anything that is wrong.`
    : "Enter your standards first.";
});

$("file").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (file) { $("source").value = await file.text(); $("sort").click(); }
  e.target.value = "";
});

$("download").addEventListener("click", () => {
  if (!valid()) return;
  const form = readForm(), a = document.createElement("a");
  a.href = URL.createObjectURL(zip(slug(form.name), makeFiles(form)));
  a.download = slug(form.name) + ".zip";
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  $("done").textContent = `Downloaded ${a.download}.`;
});

$("copy").addEventListener("click", async () => {
  if (!valid()) return;
  const message = installMessage(readForm().name);
  try {
    await navigator.clipboard.writeText(message);
    $("done").textContent = "Install message copied.";
  } catch {
    $("done").textContent = message;
  }
});

for (const id of [...LISTS, "maxWords", "guidance", "project"]) $(id).addEventListener("input", refresh);
loaded.then(refresh, () => valid());
