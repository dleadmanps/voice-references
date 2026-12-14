# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "mcp>=1.2",
#   "httpx>=0.27",
#   "pillow>=10",
# ]
# ///
# Voice References — MCP server.
# Copyright (C) 2026 dleadmanps
# SPDX-License-Identifier: GPL-3.0-or-later
"""Search the web for reference images, show them in a popup, save the picks.

The agent calls `search_references` when the user names something real. The
results are written to a state file the Omarchy popup watches; the user picks by
voice ("use 1, 2 and 4") or by clicking, and the agent calls `save_references`
to copy the originals into the project's `references/` folder with a manifest.
"""

from __future__ import annotations

import io
import ipaddress
import json
import os
import re
import socket
import time
from dataclasses import dataclass, asdict, field
from pathlib import Path
from urllib.parse import urlparse

import httpx
from PIL import Image

APP = "voice-references"
USER_AGENT = "voice-references/0.1 (+https://github.com/dleadmanps/voice-references)"
BRAVE_URL = "https://api.search.brave.com/res/v1/images/search"
OPENVERSE_URL = "https://api.openverse.org/v1/images/"

MAX_RESULTS = 20
MAX_IMAGE_BYTES = 15 * 1024 * 1024
MAX_THUMB_BYTES = 3 * 1024 * 1024
THUMB_EDGE = 480
TIMEOUT = httpx.Timeout(15.0, connect=8.0)
ALLOWED_FORMATS = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp", "GIF": "gif"}

Image.MAX_IMAGE_PIXELS = 80_000_000


# ---------------------------------------------------------------- paths


def config_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / APP


def cache_dir() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / APP


def runtime_dir() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/{APP}-{os.getuid()}"
    return Path(base) / APP


def state_path() -> Path:
    return runtime_dir() / "state.json"


def clicked_path() -> Path:
    return runtime_dir() / "clicked.json"


def load_config() -> dict:
    cfg: dict = {}
    f = config_dir() / "config.json"
    if f.is_file():
        try:
            cfg = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            cfg = {}
    if os.environ.get("BRAVE_API_KEY"):
        cfg["brave_api_key"] = os.environ["BRAVE_API_KEY"]
    return cfg


# ---------------------------------------------------------------- text helpers


def slugify(text: str, limit: int = 48) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s[:limit].strip("-")) or "reference"


def clean_text(text: object, limit: int = 160) -> str:
    """Plain, single-line, bounded text (results come from the open web)."""
    s = re.sub(r"<[^>]*>", "", str(text or ""))
    s = re.sub(r"\s+", " ", s).strip()
    return s[:limit]


def parse_picks(picks: object) -> list[int]:
    """Accept [1, 2, 4], "1, 2 and 4", "1 2 4" -> [1, 2, 4] (order kept, deduped)."""
    if picks is None:
        return []
    if isinstance(picks, (int, float)):
        items = [picks]
    elif isinstance(picks, str):
        items = re.findall(r"\d+", picks)
    else:
        items = list(picks)
    out: list[int] = []
    for p in items:
        try:
            n = int(p)
        except (TypeError, ValueError):
            continue
        if n > 0 and n not in out:
            out.append(n)
    return out


# ---------------------------------------------------------------- network safety


def is_public_http_url(url: str) -> bool:
    try:
        u = urlparse(url)
    except ValueError:
        return False
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    try:
        infos = socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80))
    except socket.gaierror:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            return False
    return True


def fetch_bytes(client: httpx.Client, url: str, limit: int) -> bytes:
    if not is_public_http_url(url):
        raise ValueError("not a public http(s) URL")
    with client.stream("GET", url, follow_redirects=True) as r:
        r.raise_for_status()
        if not is_public_http_url(str(r.url)):
            raise ValueError("redirected to a non-public URL")
        declared = r.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > limit:
            raise ValueError("image too large")
        buf = bytearray()
        for chunk in r.iter_bytes():
            buf.extend(chunk)
            if len(buf) > limit:
                raise ValueError("image too large")
    return bytes(buf)


def verify_image(data: bytes) -> tuple[str, int, int]:
    """Return (extension, width, height) or raise if not a supported image."""
    with Image.open(io.BytesIO(data)) as im:
        fmt = im.format
        im.verify()
    if fmt not in ALLOWED_FORMATS:
        raise ValueError(f"unsupported image format {fmt}")
    with Image.open(io.BytesIO(data)) as im:
        w, h = im.size
    return ALLOWED_FORMATS[fmt], w, h


def make_thumbnail(data: bytes, dest: Path) -> tuple[int, int]:
    """Re-encode to a bounded JPEG; the popup only ever loads these local files."""
    with Image.open(io.BytesIO(data)) as im:
        im.seek(0)
        im = im.convert("RGB")
        im.thumbnail((THUMB_EDGE, THUMB_EDGE))
        im.save(dest, "JPEG", quality=85)
        return im.size


# ---------------------------------------------------------------- providers


@dataclass
class Result:
    title: str
    image_url: str
    thumb_url: str
    page_url: str
    source: str
    provider: str
    query: str
    license: str = ""
    creator: str = ""


def brave_search(client: httpx.Client, key: str, query: str, count: int, safesearch: str) -> list[Result]:
    r = client.get(
        BRAVE_URL,
        params={"q": query, "count": min(max(count, 1), 100), "safesearch": safesearch},
        headers={"Accept": "application/json", "X-Subscription-Token": key},
    )
    r.raise_for_status()
    out = []
    for item in (r.json().get("results") or [])[: count * 2]:
        props = item.get("properties") or {}
        thumb = (item.get("thumbnail") or {}).get("src") or ""
        image = props.get("url") or thumb
        if not image:
            continue
        out.append(
            Result(
                title=clean_text(item.get("title")),
                image_url=image,
                thumb_url=thumb or image,
                page_url=item.get("url") or "",
                source=clean_text(item.get("source") or urlparse(item.get("url") or "").hostname or "", 80),
                provider="brave",
                query=query,
            )
        )
    return out


def openverse_search(client: httpx.Client, query: str, count: int) -> list[Result]:
    r = client.get(OPENVERSE_URL, params={"q": query, "page_size": min(max(count, 1), 20)})
    r.raise_for_status()
    out = []
    for item in r.json().get("results") or []:
        image = item.get("url") or ""
        if not image:
            continue
        lic = item.get("license") or ""
        if lic and item.get("license_version"):
            lic = f"CC {lic.upper()} {item['license_version']}" if lic not in ("pdm", "cc0") else lic.upper()
        out.append(
            Result(
                title=clean_text(item.get("title")),
                image_url=image,
                thumb_url=item.get("thumbnail") or image,
                page_url=item.get("foreign_landing_url") or "",
                source=clean_text(item.get("source") or "", 80),
                provider="openverse",
                query=query,
                license=clean_text(lic, 40),
                creator=clean_text(item.get("creator"), 80),
            )
        )
    return out


# ---------------------------------------------------------------- session state


@dataclass
class Item:
    n: int
    title: str
    source: str
    thumb: str
    result: dict = field(default_factory=dict)


def write_state(state: dict) -> None:
    d = runtime_dir()
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = d / "state.json.tmp"
    tmp.write_text(json.dumps(state, indent=1))
    tmp.replace(state_path())


def read_state() -> dict:
    try:
        return json.loads(state_path().read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def read_clicked(session: str) -> list[int]:
    try:
        data = json.loads(clicked_path().read_text())
    except (OSError, json.JSONDecodeError):
        return []
    if data.get("session") != session:
        return []
    return parse_picks(data.get("picks"))


def http_client() -> httpx.Client:
    return httpx.Client(timeout=TIMEOUT, headers={"User-Agent": USER_AGENT})


def do_search(subject: str, queries: list[str], count: int, provider: str = "auto") -> dict:
    subject = clean_text(subject, 80) or "reference"
    queries = [clean_text(q, 120) for q in queries if clean_text(q, 120)] or [subject]
    count = min(max(int(count), 1), MAX_RESULTS)
    cfg = load_config()
    key = cfg.get("brave_api_key", "")
    safesearch = cfg.get("safesearch", "strict")
    if provider == "auto":
        provider = "brave" if key else "openverse"
    if provider == "brave" and not key:
        raise ValueError(
            "No Brave API key. Put it in ~/.config/voice-references/config.json as "
            '{"brave_api_key": "..."} or set BRAVE_API_KEY.'
        )

    per_query = max(1, -(-count // len(queries)))
    notes: list[str] = []
    pools: list[list[Result]] = []
    with http_client() as client:
        for q in queries:
            try:
                if provider == "brave":
                    pools.append(brave_search(client, key, q, per_query + 4, safesearch))
                else:
                    pools.append(openverse_search(client, q, per_query + 4))
            except httpx.HTTPError as e:
                notes.append(f"search failed for '{q}': {e.__class__.__name__}")
                pools.append([])

        # Interleave the queries so each one is represented, dedupe by image URL.
        candidates: list[Result] = []
        seen: set[str] = set()
        for i in range(max((len(p) for p in pools), default=0)):
            for p in pools:
                if i < len(p) and p[i].image_url not in seen:
                    seen.add(p[i].image_url)
                    candidates.append(p[i])

        session = time.strftime("%Y%m%d-%H%M%S") + f"-{slugify(subject, 24)}"
        sdir = cache_dir() / "sessions" / session
        sdir.mkdir(parents=True, exist_ok=True)
        items: list[Item] = []
        for res in candidates:
            if len(items) >= count:
                break
            n = len(items) + 1
            try:
                data = fetch_bytes(client, res.thumb_url, MAX_THUMB_BYTES)
                verify_image(data)
                thumb = sdir / f"{n:02d}.jpg"
                make_thumbnail(data, thumb)
            except Exception:  # noqa: BLE001 - a broken result is skipped, not fatal
                continue
            items.append(Item(n=n, title=res.title, source=res.source, thumb=str(thumb), result=asdict(res)))

    state = {
        "version": 1,
        "open": bool(items),
        "session": session,
        "subject": subject,
        "queries": queries,
        "provider": provider,
        "picked": [],
        "items": [asdict(i) for i in items],
        "updated": time.time(),
    }
    (sdir / "results.json").write_text(json.dumps(state, indent=1))
    write_state(state)
    return {"state": state, "notes": notes}


def do_save(picks: object, project_dir: str, label: str | None = None) -> dict:
    state = read_state()
    if not state.get("items"):
        raise ValueError("No reference search is open. Run search_references first.")
    chosen = parse_picks(picks) or read_clicked(state["session"])
    if not chosen:
        raise ValueError("No picks given and none were clicked in the popup.")
    by_n = {i["n"]: i for i in state["items"]}
    missing = [n for n in chosen if n not in by_n]
    if missing:
        raise ValueError(f"No image numbered {', '.join(map(str, missing))}; the popup shows 1-{len(by_n)}.")

    root = Path(project_dir).expanduser().resolve()
    if not root.is_dir():
        raise ValueError(f"Project folder does not exist: {root}")
    folder = root / "references" / slugify(label or state["subject"])
    folder.mkdir(parents=True, exist_ok=True)
    manifest_path = folder / "references.json"
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, json.JSONDecodeError):
        manifest = {"subject": label or state["subject"], "images": []}
    start = len(manifest["images"]) + 1

    saved, notes = [], []
    with http_client() as client:
        for k, n in enumerate(chosen):
            item = by_n[n]
            res = item["result"]
            stem = f"{start + k:02d}-{slugify(item['title'] or state['subject'], 40)}"
            try:
                data = fetch_bytes(client, res["image_url"], MAX_IMAGE_BYTES)
                ext, w, h = verify_image(data)
                dest = folder / f"{stem}.{ext}"
                dest.write_bytes(data)
                quality = "original"
            except Exception as e:  # noqa: BLE001 - fall back to the thumbnail we already have
                notes.append(f"#{n}: original unavailable ({e.__class__.__name__}); saved the preview instead")
                dest = folder / f"{stem}.jpg"
                dest.write_bytes(Path(item["thumb"]).read_bytes())
                with Image.open(dest) as im:
                    w, h = im.size
                quality = "preview"
            entry = {
                "file": dest.name,
                "pick": n,
                "title": item["title"],
                "width": w,
                "height": h,
                "quality": quality,
                "image_url": res["image_url"],
                "page_url": res["page_url"],
                "source": res["source"],
                "provider": res["provider"],
                "license": res.get("license", ""),
                "creator": res.get("creator", ""),
                "query": res["query"],
                "saved_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
            }
            manifest["images"].append(entry)
            saved.append({"path": str(dest), **{k: entry[k] for k in ("pick", "title", "width", "height", "quality")}})
    manifest_path.write_text(json.dumps(manifest, indent=1))

    state["picked"] = chosen
    state["open"] = False
    write_state(state)
    return {"folder": str(folder), "manifest": str(manifest_path), "saved": saved, "notes": notes}


def do_close() -> None:
    state = read_state()
    if state:
        state["open"] = False
        write_state(state)


# ---------------------------------------------------------------- MCP


def build_server():
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("voice-references")

    @mcp.tool()
    def search_references(subject: str, queries: list[str] | None = None, count: int = 12, provider: str = "auto") -> str:
        """Search the web for reference images and show them, numbered, in a popup on the user's screen.

        Call this when the user names something real (a character, film, vehicle, building, creature,
        art style, product) as inspiration. `subject` is a short label for the set ("Darth Vader").
        `queries` are 1-4 specific image searches that cover what they meant ("Darth Vader helmet",
        "Darth Vader full costume"). `count` is how many images to show (1-20). `provider` is
        "auto" (Brave if a key is configured, else Openverse), "brave" or "openverse".
        Then ask the user which numbers to use and wait for their reply.
        """
        out = do_search(subject, queries or [subject], count, provider)
        st = out["state"]
        if not st["items"]:
            return "No usable images came back. Try different queries." + "".join("\n- " + n for n in out["notes"])
        lines = [f"Showing {len(st['items'])} references for '{st['subject']}' (via {st['provider']}) in the popup:"]
        for i in st["items"]:
            lines.append(f"{i['n']}. {i['title'] or '(untitled)'} — {i['source']}")
        lines += ["", "Ask the user which numbers to keep (they may also click them in the popup)."]
        lines += [f"note: {n}" for n in out["notes"]]
        return "\n".join(lines)

    @mcp.tool()
    def save_references(project_dir: str, picks: list[int] | None = None, label: str | None = None) -> str:
        """Save the images the user picked from the popup into <project_dir>/references/<label>/.

        `picks` are the numbers the user chose ([1, 2, 4]); leave it empty to use the ones they
        clicked in the popup. `project_dir` is the project the references belong to (usually the
        current working directory). `label` overrides the folder name (defaults to the subject).
        Writes the originals plus a references.json manifest with each image's source, then closes
        the popup.
        """
        out = do_save(picks, project_dir, label)
        lines = [f"Saved {len(out['saved'])} reference(s) to {out['folder']}:"]
        for s in out["saved"]:
            lines.append(f"- #{s['pick']} {s['path']} ({s['width']}x{s['height']}, {s['quality']})")
        lines.append(f"Manifest: {out['manifest']}")
        lines += [f"note: {n}" for n in out["notes"]]
        return "\n".join(lines)

    @mcp.tool()
    def close_references() -> str:
        """Close the reference popup without saving anything."""
        do_close()
        return "Popup closed."

    @mcp.tool()
    def reference_status() -> str:
        """Show the open reference search and which numbers the user has clicked in the popup."""
        st = read_state()
        if not st.get("items"):
            return "No reference search yet."
        clicked = read_clicked(st["session"])
        return json.dumps(
            {
                "open": st.get("open"),
                "subject": st.get("subject"),
                "count": len(st["items"]),
                "clicked": clicked,
                "picked": st.get("picked", []),
            }
        )

    return mcp


def main() -> None:
    import sys

    args = sys.argv[1:]
    if args[:1] == ["search"] and len(args) >= 2:
        out = do_search(args[1], args[2:] or [args[1]], 12)
        print(json.dumps({"items": len(out["state"]["items"]), "notes": out["notes"]}, indent=1))
    elif args[:1] == ["save"] and len(args) >= 3:
        print(json.dumps(do_save(args[2], args[1]), indent=1))
    elif args[:1] == ["close"]:
        do_close()
    else:
        build_server().run()


if __name__ == "__main__":
    main()
