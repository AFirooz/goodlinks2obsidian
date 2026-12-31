# goodlinks2obsidian

Exports articles from [GoodLinks](https://goodlinks.app) to an [Obsidian](https://obsidian.md) vault as Markdown,
with your highlights in their original colors.

- Highlights are marked inside the article text. Highlight notes are listed at the end.
- Highlights that can't be placed, such as text inside a code block, are listed at the end instead of being dropped.
- Code blocks get a language from the original page. If the page has none, JSON, TOML, YAML, Python, Bash, SQL and
  diff are inferred, but only when nearly certain.

## Requirements

- macOS with GoodLinks 4.2 or later, running, with API access on (GoodLinks → Settings → API)
- [uv](https://docs.astral.sh/uv/)

## Use

1. Create a `.env` file next to the script:

   ```sh
   OBSIDIAN_DIR="/Users/you/path/to/vault/GoodLinks"
   ```

2. In GoodLinks, tag articles `obsidian` and mark them as read when you finish them. Unread articles are skipped.
3. Run it:

   ```sh
   uv run goodlinks2obsidian.py
   ```

| Tag | Meaning |
|---|---|
| `obsidian` | Waiting to be exported, once marked as read |
| `obsidian-moved` | Exported |
| `obsidian-failed` | Failed. Change it back to `obsidian` to retry |

To change the highlight colors, edit `ZOTERO_HEX` in the script.

To run it on a schedule, use a launchd agent that calls `uv run /full/path/to/goodlinks2obsidian.py`.

## Tests

```sh
uv run test_goodlinks2obsidian.py
```

## License

[MIT](LICENSE)
