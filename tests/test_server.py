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
