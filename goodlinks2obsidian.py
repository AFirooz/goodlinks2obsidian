#!/usr/bin/env python3
# /// script
# requires-python = ">=3.11"
# dependencies = ["beautifulsoup4>=4.12", "markdownify>=1.0", "python-dotenv>=1.0", "pyyaml>=6.0"]
# ///
"""
Move read GoodLinks articles tagged `obsidian` into an Obsidian folder as .md notes.

.env next to this script:
    OBSIDIAN_DIR=/Users/you/path/to/vault/GoodLinks

Run:  uv run goodlinks2obsidian.py
"""
import ast
import json
import os
import re
import subprocess
import sys
import tomllib
import urllib.request
from itertools import groupby
from pathlib import Path

import yaml
from bs4 import BeautifulSoup, NavigableString
from dotenv import load_dotenv
from markdownify import MarkdownConverter

load_dotenv(Path(__file__).parent / ".env")
OBSIDIAN_DIR = Path(os.environ["OBSIDIAN_DIR"]).expanduser()
GOODLINKS = os.getenv("GOODLINKS_CLI", "/Applications/GoodLinks.app/Contents/MacOS/CLI/goodlinks")

SOURCE_TAG, DONE_TAG, FAILED_TAG = "obsidian", "obsidian-moved", "obsidian-failed"

# What each color means to me, using Zotero's colors so notes look the same from both apps.
# The trailing "66" is ~40% opacity so text stays readable in light and dark themes.
# The names match the `color` field that GoodLinks 4.2+ returns.
ZOTERO_HEX = {
    "yellow": "#ffd400",  # notes / interesting
    "orange": "#f19837",  # definition (Zotero only)
    "cyan":   "#ff00ff",  # very important / resonates (GoodLinks cyan = Zotero pink)
    "green":  "#5fb236",  # examples
    "red":    "#ff6666",  # disagree / don't understand / questions
    "blue":   "#2ea8e5",  # citation / larger research question
    "purple": "#a28ae5",  # chapter or heading
    "gray":   "#aaaaaa",  # skipped part (Zotero only)
}


def gl(*args, as_json=True):
    """Run the GoodLinks CLI."""
    r = subprocess.run([GOODLINKS, *args], capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(r.stderr.strip() or f"goodlinks {' '.join(args)} failed")
    return json.loads(r.stdout) if as_json else r.stdout


# --- code-block languages -------------------------------------------------
# GoodLinks strips language classes from <pre>, so read them from the original page.
# If the page names none, infer it, but only when nearly certain. Otherwise leave it out.
LANG = re.compile(r"(?:language|lang|highlight-source)-([\w+#-]+)")


def squash(text):
    return re.sub(r"\s+", "", text)


def languages_from_original(url):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        html = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "replace")
    except Exception:
        return {}  # page unreachable: code blocks just won't have a language
    langs = {}
    for pre in BeautifulSoup(html, "html.parser").find_all("pre"):
        for node in [pre.find("code"), pre, *list(pre.parents)[:3]]:
            m = node and LANG.search(" ".join(node.get("class") or []))
            if m:
                langs[squash(pre.get_text())] = m.group(1).lower()
                break
    return langs


def is_json(code):
    try:
        data = json.loads(code)
    except ValueError:
        return False
    return bool(data) and (isinstance(data, dict)
                           or isinstance(data, list) and all(isinstance(x, dict) for x in data))


def is_toml(code):
    if not re.search(r"^\[\[?[\w.\"-]+\]\]?\s*(#.*)?$", code, re.M):  # needs a [section]
        return False
    try:
        return any(tomllib.loads(code).values())
    except tomllib.TOMLDecodeError:
        return False


def is_python(code):
    if re.match(r"\s*>>> ", code):
        return True
    try:
        nodes = list(ast.walk(ast.parse(code)))
    except (SyntaxError, ValueError):
        return False
    # Parsing isn't enough (a single word is valid Python): needs a clearly Python construct.
    return any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.ImportFrom))
               or isinstance(n, ast.Import) and any(a.asname for a in n.names) for n in nodes)


def is_config(d):
    """A mapping whose keys are all single words, which rules out prose like `Next steps: ...`."""
    return isinstance(d, dict) and bool(d) and all(re.fullmatch(r"[\w./-]+", str(k)) for k in d)


def is_nested(d):
    if isinstance(d, list):
        return bool(d) and all(map(is_config, d)) and any(len(x) > 1 for x in d)
    return is_config(d) and any(is_config(v) or is_nested(v) for v in d.values())


def is_yaml(code):
    if code.lstrip().startswith(("{", "[")):
        return False
    try:
        docs = [d for d in yaml.safe_load_all(code) if d is not None]
    except (yaml.YAMLError, ValueError):
        return False
    return bool(docs) and all(map(is_nested, docs))


def is_diff(code):
    return bool(re.search(r"^diff --git ", code, re.M) or re.search(r"^--- .*\n\+\+\+ .*\n@@ -\d", code, re.M))


def is_sql(code):
    code = re.sub(r"^\s*--.*$", "", code, flags=re.M).strip()  # comments
    # "Select an item from the menu" is prose, so lowercase only counts if it ends like a statement.
    return bool(re.match(
        r"SELECT\s.*\sFROM\s|INSERT\s+INTO\s|DELETE\s+FROM\s|UPDATE\s+\S+\s+SET\s|WITH\s+\w+\s+AS\s*\("
        r"|(CREATE|ALTER|DROP)\s+(OR\s+REPLACE\s+)?(TABLE|VIEW|INDEX|DATABASE|SCHEMA)\s",
        code, re.S | (re.I if code.endswith(";") else 0)))


def infer_language(code):
    if re.match(r"\s*#!.*\b(ba|z)?sh\b", code):
        return "bash"
    if re.match(r"\s*#!.*\bpython", code):
        return "python"
    for lang, matches in (("json", is_json), ("toml", is_toml), ("diff", is_diff), ("sql", is_sql),
                          ("python", is_python), ("yaml", is_yaml)):
        if matches(code):
            return lang
    return ""


class Converter(MarkdownConverter):
    def convert_mark(self, el, text, parent_tags):
        return f'<mark style="{el["style"]}">{text}</mark>'


def to_markdown(soup, langs):
    def language(pre):
        code = pre.get_text()
        return langs.get(squash(code)) or infer_language(code)

    return Converter(
        heading_style="ATX", bullets="-", escape_underscores=False, code_language_callback=language,
    ).convert_soup(soup).strip()


# --- highlights & notes ---------------------------------------------------
def letters(text):
    """Letters and digits only, so spacing, bullets and punctuation can't break a match."""
    return "".join(c for c in text if c.isalnum())


def add_highlights(soup, highlights):
    """Wrap each highlight in <mark> in the article HTML. Return the ones that couldn't be placed."""
    nodes = [n for n in soup.find_all(string=True) if type(n) is NavigableString]
    in_pre = [n.find_parent("pre") is not None for n in nodes]
    chars = [(i, j) for i, n in enumerate(nodes) for j, c in enumerate(n) if c.isalnum()]
    text = "".join(nodes[i][j] for i, j in chars)
    paint = [[None] * len(n) for n in nodes]  # the highlight covering each character
    unplaced = []

    def is_free(spot):
        return not any(paint[i][j] for i, j in spot)

    def is_whole_words(spot):
        (i, j), (i2, j2) = spot[0], spot[-1]
        return not nodes[i][:j][-1:].isalnum() and not nodes[i2][j2 + 1:][:1].isalnum()

    # Longest first. A repeated phrase takes the first place no other highlight uses.
    for h in sorted(highlights, key=lambda h: -len(h["content"])):
        content = h["content"].strip()
        no_numbers = re.sub(r"^\s*\d+[.)]\s+", "", content, flags=re.M)  # list numbers aren't in the HTML
        for want in filter(None, (letters(content), letters(no_numbers))):
            spots = [chars[m.start():m.start() + len(want)] for m in re.finditer(f"(?={re.escape(want)})", text)]
            spots = [s for s in spots if not all(in_pre[i] for i, _ in s)]  # can't mark text in a code block
            if spots:
                break
        else:
            unplaced.append(h)
            continue
        free = [s for s in spots if is_free(s)]
        spot = ([s for s in free if is_whole_words(s)] or free or spots)[0]

        (i, j), (i2, j2) = spot[0], spot[-1]
        j2 += 1
        for c in reversed(re.match(r"[\W_]*", content)[0]):  # opening quote or bracket
            if j and nodes[i][j - 1] == c:
                j -= 1
        for c in re.search(r"[\W_]*$", content)[0]:  # closing punctuation
            if nodes[i2][j2:j2 + 1] == c:
                j2 += 1
        for n in range(i, i2 + 1):
            start, end = (j if n == i else 0), (j2 if n == i2 else len(nodes[n]))
            paint[n][start:end] = [h] * (end - start)

    def mark(h):
        color = ZOTERO_HEX.get(h.get("color"), ZOTERO_HEX["yellow"])
        return soup.new_tag("mark", style=f"background: {color}66")

    for n, node in enumerate(nodes):
        if in_pre[n] or not node.strip() or not any(paint[n]):
            continue
        code = node.find_parent(["code", "kbd", "samp"])
        if code:  # a mark inside `code` would show as text, so it goes around it
            if code.parent.name != "mark":
                code.wrap(mark(next(filter(None, paint[n]))))
            continue
        pieces = []
        for _, group in groupby(range(len(node)), key=lambda j: id(paint[n][j])):
            group = list(group)
            piece, h = NavigableString(node[group[0]:group[-1] + 1]), paint[n][group[0]]
            if h and piece.strip():
                tag = mark(h)
                tag.append(piece)
                piece = tag
            pieces.append(piece)
        node.replace_with(*pieces)
    return unplaced


def quote(text):
    return "\n".join("> " + line for line in text.splitlines())


def unplaced_section(highlights):
    if not highlights:
        return ""
    return "## Highlights not placed in the text\n\n" + "\n\n".join(
        f"{quote(h['content'])}\n\n[↗]({h['deeplink']})" for h in highlights)


def notes_section(highlights):
    noted = [h for h in highlights if h.get("note")]
    if not noted:
        return ""
    return "## Notes\n\n" + "\n\n".join(
        f"{quote(h['content'])}\n\n{h['note']} [↗]({h['deeplink']})" for h in noted)


# --- note file ------------------------------------------------------------
def frontmatter(link):
    skip = {SOURCE_TAG, DONE_TAG, FAILED_TAG}
    tags = [re.sub(r"[^\w/-]+", "-", t).strip("-") for t in link.get("tags") or [] if t not in skip]
    lines = ["---", f"url: {json.dumps(link['url'])}"]
    if link.get("author"):
        lines.append(f"author: {json.dumps(link['author'])}")
    lines.append(f"saved: {link['addedAt'][:10]}")
    lines.append(f"goodlinks: {json.dumps(link['deeplink'])}")
    if tags:
        lines += ["tags:"] + [f"  - {t}" for t in tags]
    return "\n".join(lines + ["---"])


def note_path(link):
    name = re.sub(r'[\\/:*?"<>|#^\[\]]+', " ", link.get("title") or "Untitled")
    name = re.sub(r"\s+", " ", name).strip()[:120] or "Untitled"
    path = OBSIDIAN_DIR / f"{name}.md"
    return path if not path.exists() else OBSIDIAN_DIR / f"{name} ({link['id'][:6]}).md"


def export(link):
    html = gl("link", "content", link["id"], "--format", "html", as_json=False)
    if not html.strip():
        raise RuntimeError("no article content")
    soup = BeautifulSoup(html, "html.parser")

    highlights, unplaced = [], []
    if link.get("highlighted"):
        highlights = gl("highlight", "search", "--link-id", link["id"], "--limit", "1000")["data"]
        unplaced = add_highlights(soup, highlights)
    body = to_markdown(soup, languages_from_original(link["url"]))

    note = "\n\n".join(filter(None, [
        frontmatter(link), body, notes_section(highlights), unplaced_section(unplaced)]))
    note_path(link).write_text(note + "\n", encoding="utf-8")


def main():
    OBSIDIAN_DIR.mkdir(parents=True, exist_ok=True)
    for link in gl("link", "search", "--tag", SOURCE_TAG, "--read", "--limit", "1000")["data"]:
        title = link.get("title") or link["url"]
        try:
            export(link)
            gl("link", "edit", link["id"], "--add-tag", DONE_TAG, "--remove-tag", SOURCE_TAG, as_json=False)
            print("✓", title)
        except Exception as e:
            print("✗", title, "-", e, file=sys.stderr)
            try:
                gl("link", "edit", link["id"], "--add-tag", FAILED_TAG, "--remove-tag", SOURCE_TAG, as_json=False)
            except Exception:
                pass


if __name__ == "__main__":
    main()
