# SPDX-License-Identifier: GPL-3.0-or-later
# Run: uv run --with pytest --with httpx --with pillow --with mcp pytest -q tests
import io
import json
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))
import voice_references as vr  # noqa: E402


@pytest.mark.parametrize(
    "given,expected",
    [
        ([1, 2, 4], [1, 2, 4]),
        ("1, 2 and 4", [1, 2, 4]),
        ("4 4 2", [4, 2]),
        ("zero 0 -3", [3]),
        (None, []),
        (7, [7]),
    ],
)
def test_parse_picks(given, expected):
    assert vr.parse_picks(given) == expected


def test_clean_text_strips_markup_and_bounds():
    assert vr.clean_text('<img src="https://x.invalid/t">Vader <b>helmet</b>\n\n') == "Vader helmet"
    assert len(vr.clean_text("x" * 500)) == 160


def test_slugify():
    assert vr.slugify("Darth Vader: Helmet!") == "darth-vader-helmet"
    assert vr.slugify("///") == "reference"


@pytest.mark.parametrize(
    "url", ["http://localhost/x.png", "http://127.0.0.1/x", "file:///etc/passwd", "ftp://example.com/x", "http://[::1]/"]
)
def test_rejects_non_public_urls(url):
    assert not vr.is_public_http_url(url)


def _png(w=10, h=8):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), "red").save(buf, "PNG")
    return buf.getvalue()


def test_verify_image_accepts_png_and_rejects_text():
    assert vr.verify_image(_png()) == ("png", 10, 8)
    with pytest.raises(Exception):
        vr.verify_image(b"<svg xmlns='http://www.w3.org/2000/svg'/>")


def test_thumbnail_is_bounded_jpeg(tmp_path):
    dest = tmp_path / "01.jpg"
    w, h = vr.make_thumbnail(_png(2000, 1000), dest)
    assert max(w, h) == vr.THUMB_EDGE
    assert Image.open(dest).format == "JPEG"


def test_save_uses_clicked_picks_and_falls_back_to_preview(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    thumb = tmp_path / "02.jpg"
    vr.make_thumbnail(_png(), thumb)
    state = {
        "open": True, "session": "s1", "subject": "Test Thing", "picked": [],
        "items": [{"n": 2, "title": "Two", "source": "ex", "thumb": str(thumb),
                   "result": {"image_url": "http://127.0.0.1/blocked.png", "page_url": "", "source": "ex",
                              "provider": "openverse", "query": "q", "license": "CC0", "creator": ""}}],
    }
    vr.write_state(state)
    (vr.runtime_dir() / "clicked.json").write_text(json.dumps({"session": "s1", "picks": [2]}))
    proj = tmp_path / "proj"
    proj.mkdir()
    out = vr.do_save(None, str(proj))
    assert out["saved"][0]["quality"] == "preview"
    manifest = json.loads((proj / "references" / "test-thing" / "references.json").read_text())
    assert manifest["images"][0]["pick"] == 2
    assert vr.read_state()["open"] is False


def test_save_rejects_unknown_numbers(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path / "run"))
    vr.write_state({"open": True, "session": "s", "subject": "x", "items": [{"n": 1, "title": "", "source": "",
                    "thumb": "", "result": {}}]})
    with pytest.raises(ValueError, match="No image numbered 5"):
        vr.do_save([5], str(tmp_path))


def test_page_parser_prefers_og_image_and_skips_icons():
    p = vr._PageImages()
    p.feed(
        '<html><head><title>Vader - Wiki</title><meta property="og:image" content="/img/main.jpg">'
        '</head><body><img src="/logo.png" width="300"><img src="/tiny.jpg" width="40" height="40">'
        '<img src="/a.jpg" srcset="/a-320.jpg 320w, /a-1280.jpg 1280w"><img src="data:image/png;base64,xx">'
        "</body></html>"
    )
    assert p.title == "Vader - Wiki"
    assert p.meta == ["/img/main.jpg"]
    assert [src for _, src, _ in p.imgs] == ["/a-1280.jpg"]


def test_image_hash_matches_resized_copies():
    big = Image.new("RGB", (400, 300))
    for x in range(400):
        for y in range(300):
            big.putpixel((x, y), (x % 256, y % 256, (x * y) % 256))
    def enc(im):
        b = io.BytesIO(); im.save(b, "JPEG"); return b.getvalue()
    h1 = vr.image_hash(enc(big))
    h2 = vr.image_hash(enc(big.resize((200, 150))))
    other = vr.image_hash(enc(Image.new("RGB", (400, 300), "white").rotate(45)))
    assert vr.is_duplicate(h2, [h1])
    assert not vr.is_duplicate(other, [h1]) or h1 == other


def test_pages_requires_urls():
    with pytest.raises(ValueError):
        vr.do_pages("x", [])


def test_server_builds_and_lists_tools():
    import asyncio
    server = vr.build_server()
    tools = asyncio.run(server.list_tools())
    names = {getattr(t, "name", None) for t in (tools.tools if hasattr(tools, "tools") else tools)}
    assert {"show_references_from_pages", "search_references", "save_references", "close_references"} <= names
