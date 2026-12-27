# /// script
# requires-python = ">=3.11"
# dependencies = ["pytest", "beautifulsoup4>=4.12", "markdownify>=1.0", "python-dotenv>=1.0", "pyyaml>=6.0"]
# ///
"""Run:  uv run test_goodlinks2obsidian.py"""
import os
import re
import sys

os.environ["OBSIDIAN_DIR"] = "/nonexistent"  # never the real vault

import pytest
from bs4 import BeautifulSoup

from goodlinks2obsidian import add_highlights, infer_language, to_markdown


def render(html, *highlights):
    """Convert, with marks shortened to [color-hex|text]."""
    soup = BeautifulSoup(html, "html.parser")
    hs = [{"content": h, "color": "yellow"} if isinstance(h, str) else h for h in highlights]
    unplaced = add_highlights(soup, hs)
    md = to_markdown(soup, {})
    return re.sub(r'<mark style="background: #(\w{6})66">(.*?)</mark>', r"{\2}", md, flags=re.S), unplaced


@pytest.mark.parametrize("html, highlights, expected", [
    ("<p>One two three.</p>", ["two"], "One {two} three."),
    ("<p>One “two three.”</p>", ["“two three.”"], "One {“two three.”}"),
    ("<p>See <b>bold.</b> And <a href='u'>link</a> end</p>", ["See bold. And link"],
     "{See }**{bold.}**{ And }[{link}](u) end"),
    ("<p>Intro:</p><ul><li>First a</li><li>Second b</li></ul>", ["Intro:\n\n- First a\n- Second b"],
     "{Intro:}\n\n- {First a}\n- {Second b}"),
    ("<ol><li>First a</li><li>Second b</li></ol>", ["1. First a\n2. Second b"], "1. {First a}\n2. {Second b}"),
    ("<p>Set <code>x = 1</code> now</p>", ["Set x = 1 now"], "{Set }{`x = 1`}{ now}"),
    ("<p>start art</p>", ["art"], "start {art}"),                               # whole word first
    ("<p>go. go. go.</p>", ["go", "go"], "{go}. {go}. go."),                    # repeats
    ("<p>the background is red</p>", ["the background is red", "background"], "{the }{background}{ is red}"),
    ("<p>Before</p><pre>x = 1</pre><p>After</p>", ["Before\n\nx = 1\n\nAfter"],
     "{Before}\n\n```\nx = 1\n```\n\n{After}"),
])
def test_highlights(html, highlights, expected):
    md, unplaced = render(html, *highlights)
    assert md == expected
    assert unplaced == []


def test_unplaced_are_returned():
    md, unplaced = render("<p>Text</p><pre>only code</pre>", "missing", "only code")
    assert "{" not in md
    assert {h["content"] for h in unplaced} == {"missing", "only code"}


def test_color():
    soup = BeautifulSoup("<p>hey</p>", "html.parser")
    add_highlights(soup, [{"content": "hey", "color": "cyan"}])
    assert to_markdown(soup, {}) == '<mark style="background: #ff00ff66">hey</mark>'


@pytest.mark.parametrize("lang, code", [
    ("json", '{"a": {"b": [1]}}'), ("json", '[{"a": 1}]'),
    ("toml", '[project]\nname = "x"\n'), ("toml", '[[tool.uv.index]]\nurl = "x"\n'),
    ("yaml", "services:\n  web:\n    image: x\n"), ("yaml", "- name: a\n  hosts: b\n"),
    ("yaml", "on: push\njobs:\n  test:\n    runs-on: ubuntu\n"),
    ("python", "import numpy as np\nx = np.ones(3)"), ("python", "def f(x):\n    return x"),
    ("python", ">>> 1 + 1\n2"), ("python", "#!/usr/bin/env python3\nprint(1)"),
    ("bash", "#!/bin/bash\necho hi"), ("bash", "#!/usr/bin/env bash\necho hi"),
    ("sql", "SELECT a\nFROM b"), ("sql", "-- users\nselect a from b;"), ("sql", "CREATE TABLE t (id int);"),
    ("sql", "WITH x AS (SELECT 1) SELECT * FROM x"),
    ("diff", "diff --git a/x b/x\nindex 1..2"), ("diff", "--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b"),
    # not certain, so no language
    ("", "hello"), ("", "[1, 2]"), ("", "42"), ("", "x = 1"), ("", "git status"), ("", "npm install x"),
    ("", "Note: do this\nWarning: not that"), ("", "Steps:\n- do this\n- do that"),
    ("", 'const x = require("y");'), ("", "import java.util.List;"), ("", 'import x from "y"'),
    ("", "Select an item from the menu"), ("", "Update the docs and set the date"), ("", "- one\n- two"), ("", "{a: {b: 1}}"), ("", "[What needs to happen, and why.]\n"),
    ("", "Write a skill that explains how to check a change."), ("", "/.github/  @your-org/team"),
])
def test_infer_language(lang, code):
    assert infer_language(code) == lang


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q", "-p", "no:cacheprovider"]))
