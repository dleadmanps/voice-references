# Voice References

Say what inspired you and pick reference images by voice.

You dictate into your coding agent with Superwhisper, Voxtype, Hex or any
dictation tool: *"make the villain inspired by Darth Vader, but more samurai."*
The agent notices the real-world reference, searches for images and shows a
numbered grid in a popup over your screen. You say *"use 1, 2 and 4."* The
originals are saved to `references/` in your project, with a manifest of where
each one came from. They're ready for modeling, texturing or image-to-3D.

```
you (dictating) ──▶ Claude Code ──▶ search_references ──▶ popup (numbered grid)
                         ▲                                     │
                         └── "use 1, 2 and 4" ◀── you ◀────────┘
                         │
                         └──▶ save_references ──▶ <project>/references/<subject>/
```

The popup never takes keyboard focus, so your dictation keeps going into the
terminal while it's up. You can also click images to pick them, then say "use the
ones I clicked."

## Parts

| Part | What it is |
|---|---|
| `skills/voice-references/` | Claude Code skill: when to search (real, named things), how to ask for and save picks |
| `server/voice_references.py` | MCP server (Python, run with `uv`): `show_references_from_pages`, `search_references`, `save_references`, `close_references`, `reference_status` |
| `manifest.json`, `Popup.qml`, `Model.js` | [Omarchy](https://omarchy.org) shell plugin: the picker popup |

The server and popup talk through `$XDG_RUNTIME_DIR/voice-references/state.json`
(results) and `clicked.json` (clicks), so the server works without the popup and
the popup could be ported to other desktops.

## Install

You need [`uv`](https://docs.astral.sh/uv/) and Claude Code. The popup needs
Omarchy.

```bash
# Claude Code plugin (skill + MCP server)
claude plugin marketplace add dleadmanps/voice-references
claude plugin install voice-references@voice-references

# Omarchy popup
omarchy plugin add https://github.com/dleadmanps/voice-references
omarchy plugin enable dleadman.voice-references
```

Restart Claude Code after installing.

### Where images come from (no API key needed)

1. **Your agent's own web search** (default). The agent searches the web as it
   normally does, such as Claude Code's built-in WebSearch, and hands the best
   result pages to `show_references_from_pages`. The server reads each page's
   preview image and its largest pictures, skips icons and logos, and removes
   near-duplicates. This gives the best results for characters, films and games.
2. **Wikimedia Commons + Openverse** (`search_references`). These are image
   libraries with openly licensed photos. They're used when the agent has no web
   search, and for plain real-world subjects such as animals, buildings, vehicles
   and historical objects.
3. **Brave Image Search** (optional). If you'd rather use a real image-search
   API, get a key at <https://api-dashboard.search.brave.com/> and:

   ```bash
   mkdir -p ~/.config/voice-references
   printf '{"brave_api_key": "YOUR_KEY"}\n' > ~/.config/voice-references/config.json
   chmod 600 ~/.config/voice-references/config.json
   ```

   `search_references` then uses Brave. `"safesearch"` can be `"strict"`
   (default), `"moderate"` or `"off"`.

Some sites refuse automated requests. Those pages are skipped and reported.

## Saved files

```
references/darth-vader/
├── 01-darth-vader-helmet.jpg
├── 02-darth-vader-costume.png
└── references.json   # source page, image URL, license (when known), query, size
```

Saving the same subject again continues the numbering.

## Safety

- Thumbnails are downloaded, checked and re-encoded to JPEG by the server. The
  popup only loads those local files, never URLs, and renders all text as plain
  text.
- Downloads are limited to public `http(s)` addresses (no localhost or private
  networks), size-limited and checked to be real images.
- References are for inspiration. Copyrighted characters and designs stay their
  owners'. Don't ship one-to-one copies.

## Development

```bash
node tests/model.test.mjs
uv run --with pytest --with httpx --with pillow --with mcp pytest -q tests

# Try the server by hand
uv run --script server/voice_references.py pages "Darth Vader" https://en.wikipedia.org/wiki/Darth_Vader
uv run --script server/voice_references.py search "samurai armor" "samurai helmet"
uv run --script server/voice_references.py save ~/some/project "1, 3"
```

## License

GPL-3.0-or-later. You're free to use, change and share it. If you distribute a
modified version, it must also be open source under the GPL. See [LICENSE](LICENSE).
