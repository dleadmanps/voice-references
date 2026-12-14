# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "mcp>=1.2,<3",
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

import html.parser
import io
import ipaddress
import json
import os
import re
import socket
import time
from dataclasses import dataclass, asdict, field
from pathlib import Path
from urllib.parse import urljoin, urlparse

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


def image_hash(data: bytes) -> int:
    """64-bit difference hash: near-identical pictures (resizes, recompressions) hash alike."""
    with Image.open(io.BytesIO(data)) as im:
        im.seek(0)
        small = im.convert("L").resize((9, 8))
    px = list(small.tobytes())
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return bits


def is_duplicate(h: int, seen: list[int], distance: int = 6) -> bool:
    return any(bin(h ^ other).count("1") <= distance for other in seen)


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


COMMONS_URL = "https://commons.wikimedia.org/w/api.php"


def commons_search(client: httpx.Client, query: str, count: int) -> list[Result]:
    r = client.get(
        COMMONS_URL,
        params={
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrsearch": f"{query} filetype:bitmap",
            "gsrnamespace": 6,
            "gsrlimit": min(max(count, 1), 30),
            "prop": "imageinfo",
            "iiprop": "url|size|extmetadata",
            "iiurlwidth": THUMB_EDGE,
        },
    )
    r.raise_for_status()
    pages = sorted(((r.json().get("query") or {}).get("pages") or {}).values(), key=lambda p: p.get("index", 0))
    out = []
    for page in pages:
        info = (page.get("imageinfo") or [{}])[0]
        if not info.get("url"):
            continue
        meta = info.get("extmetadata") or {}
        title = re.sub(r"^File:|\.[a-zA-Z0-9]+$", "", page.get("title") or "")
        out.append(
            Result(
                title=clean_text(title),
                image_url=info["url"],
                thumb_url=info.get("thumburl") or info["url"],
                page_url=info.get("descriptionurl") or "",
                source="Wikimedia Commons",
                provider="wikimedia",
                query=query,
                license=clean_text((meta.get("LicenseShortName") or {}).get("value"), 40),
                creator=clean_text((meta.get("Artist") or {}).get("value"), 80),
            )
        )
    return out


# ---------------------------------------------------------------- images from web pages


MAX_PAGE_BYTES = 3 * 1024 * 1024
MIN_EDGE = 200  # smaller than this is an icon, a logo or a button
SKIP_IMAGE = re.compile(r"(sprite|logo|icon|avatar|favicon|badge|button|pixel|spacer|blank|placeholder|emoji)", re.I)


class _PageImages(html.parser.HTMLParser):
    """Collects the images a page itself calls its main ones, best first."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.meta: list[str] = []
        self.imgs: list[tuple[int, str, str]] = []
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key in ("og:image", "og:image:url", "og:image:secure_url", "twitter:image", "twitter:image:src"):
                if a.get("content"):
                    self.meta.append(a["content"])
            if key == "og:title" and a.get("content") and not self.title:
                self.title = a["content"]
        elif tag == "link" and "image_src" in a.get("rel", "") and a.get("href"):
            self.meta.append(a["href"])
        elif tag == "img":
            src = a.get("data-src") or a.get("data-original") or a.get("src") or ""
            srcset = a.get("srcset") or a.get("data-srcset") or ""
            if srcset:
                # The widest candidate of a srcset.
                best, best_w = "", 0
                for part in srcset.split(","):
                    bits = part.strip().split()
                    if not bits:
                        continue
                    w = int(re.sub(r"\D", "", bits[1]) or 0) if len(bits) > 1 and bits[1].endswith("w") else 0
                    if w >= best_w:
                        best, best_w = bits[0], w
                src = best or src
            if not src or src.startswith("data:") or SKIP_IMAGE.search(src) or SKIP_IMAGE.search(a.get("class", "")):
                return
            try:
                w = int(re.sub(r"\D", "", a.get("width", "")) or 0)
                h = int(re.sub(r"\D", "", a.get("height", "")) or 0)
            except ValueError:
                w = h = 0
            if (w and w < MIN_EDGE) or (h and h < MIN_EDGE):
                return
            self.imgs.append((w * h, src, a.get("alt", "")))
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title and not self.title:
            self.title = data


def page_images(client: httpx.Client, url: str, per_page: int) -> tuple[str, list[tuple[str, str]]]:
    """Return (page title, [(image URL, alt)]) for a web page, main image first."""
    if not is_public_http_url(url):
        raise ValueError("not a public http(s) URL")
    with client.stream("GET", url, follow_redirects=True, headers={"Accept": "text/html,*/*;q=0.5"}) as r:
        r.raise_for_status()
        final = str(r.url)
        ctype = r.headers.get("content-type", "")
        buf = bytearray()
        for chunk in r.iter_bytes():
            buf.extend(chunk)
            if len(buf) > MAX_PAGE_BYTES:
                break
    if ctype.startswith("image/"):
        return "", [(final, "")]
    parser = _PageImages()
    parser.feed(buf.decode(r.encoding or "utf-8", errors="replace"))
    found: list[tuple[str, str]] = []
    seen: set[str] = set()
    sized = sorted(parser.imgs, key=lambda t: -t[0])
    for src, alt in [(m, "") for m in parser.meta] + [(s, alt) for _, s, alt in sized]:
        absolute = urljoin(final, src.strip())
        if absolute in seen or not absolute.startswith(("http://", "https://")):
            continue
        seen.add(absolute)
        found.append((absolute, alt))
        if len(found) >= per_page:
            break
    return clean_text(parser.title, 120), found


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


def build_session(
    client: httpx.Client, subject: str, queries: list[str], provider: str, pools: list[list[Result]], count: int
) -> dict:
    """Download, check and number the candidates, then show them in the popup."""
    candidates: list[Result] = []
    seen: set[str] = set()
    # Interleave the pools so each query or page is represented; dedupe by image URL.
    for i in range(max((len(p) for p in pools), default=0)):
        for p in pools:
            if i < len(p) and p[i].image_url not in seen:
                seen.add(p[i].image_url)
                candidates.append(p[i])

    session = time.strftime("%Y%m%d-%H%M%S") + f"-{slugify(subject, 24)}"
    sdir = cache_dir() / "sessions" / session
    sdir.mkdir(parents=True, exist_ok=True)
    items: list[Item] = []
    hashes: list[int] = []
    for res in candidates:
        if len(items) >= count:
            break
        n = len(items) + 1
        try:
            limit = MAX_THUMB_BYTES if res.thumb_url != res.image_url else MAX_IMAGE_BYTES
            data = fetch_bytes(client, res.thumb_url, limit)
            _, w, h = verify_image(data)
            if min(w, h) < MIN_EDGE and res.provider == "web":
                continue
            h64 = image_hash(data)
            if is_duplicate(h64, hashes):
                continue
            hashes.append(h64)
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
    return state


def do_search(subject: str, queries: list[str], count: int, provider: str = "auto") -> dict:
    subject = clean_text(subject, 80) or "reference"
    queries = [clean_text(q, 120) for q in queries if clean_text(q, 120)] or [subject]
    count = min(max(int(count), 1), MAX_RESULTS)
    cfg = load_config()
    key = cfg.get("brave_api_key", "")
    safesearch = cfg.get("safesearch", "strict")
    if provider == "auto":
        provider = "brave" if key else "wikimedia+openverse"
    if provider == "brave" and not key:
        raise ValueError(
            "No Brave API key. Put it in ~/.config/voice-references/config.json as "
            '{"brave_api_key": "..."} or set BRAVE_API_KEY.'
        )
    sources = {
        "brave": ["brave"],
        "wikimedia": ["wikimedia"],
        "openverse": ["openverse"],
        "wikimedia+openverse": ["wikimedia", "openverse"],
    }.get(provider)
    if not sources:
        raise ValueError("provider must be auto, brave, wikimedia, openverse or wikimedia+openverse")

    per_query = max(1, -(-count // (len(queries) * len(sources))))
    notes: list[str] = []
    pools: list[list[Result]] = []
    with http_client() as client:
        for q in queries:
            for src in sources:
                try:
                    if src == "brave":
                        pools.append(brave_search(client, key, q, per_query + 4, safesearch))
                    elif src == "wikimedia":
                        pools.append(commons_search(client, q, per_query + 4))
                    else:
                        pools.append(openverse_search(client, q, per_query + 4))
                except httpx.HTTPError as e:
                    notes.append(f"{src} search failed for '{q}': {e.__class__.__name__}")
        state = build_session(client, subject, queries, provider, pools, count)
    return {"state": state, "notes": notes}


def do_pages(subject: str, pages: list, count: int = 12, per_page: int = 3) -> dict:
    """Show the main images of web pages the agent's own web search found."""
    subject = clean_text(subject, 80) or "reference"
    count = min(max(int(count), 1), MAX_RESULTS)
    per_page = min(max(int(per_page), 1), 6)
    entries: list[tuple[str, str]] = []
    for p in pages[:20]:
        if isinstance(p, dict):
            url, title = str(p.get("url") or ""), clean_text(p.get("title"))
        else:
            url, title = str(p), ""
        if url:
            entries.append((url.strip(), title))
    if not entries:
        raise ValueError("Give at least one page URL from your web search.")

    notes: list[str] = []
    pools: list[list[Result]] = []
    with http_client() as client:
        for url, title in entries:
            try:
                page_title, images = page_images(client, url, per_page)
            except Exception as e:  # noqa: BLE001 - one unreadable page shouldn't stop the rest
                notes.append(f"couldn't read {urlparse(url).hostname}: {e.__class__.__name__}")
                continue
            if not images:
                notes.append(f"no images found on {urlparse(url).hostname}")
                continue
            host = (urlparse(url).hostname or "").removeprefix("www.")
            pools.append(
                [
                    Result(
                        title=clean_text(alt) or title or page_title or subject,
                        image_url=img,
                        thumb_url=img,
                        page_url=url,
                        source=clean_text(host, 80),
                        provider="web",
                        query=subject,
                    )
                    for img, alt in images
                ]
            )
        state = build_session(client, subject, [subject], "web", pools, count)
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
    try:  # mcp 2.x
        from mcp.server.mcpserver import MCPServer
    except ImportError:  # mcp 1.x
        from mcp.server.fastmcp import FastMCP as MCPServer

    mcp = MCPServer("voice-references")

    def shown(out: dict, retry: str) -> str:
        st = out["state"]
        if not st["items"]:
            return f"No usable images came back. {retry}" + "".join("\n- " + n for n in out["notes"])
        lines = [f"Showing {len(st['items'])} references for '{st['subject']}' (via {st['provider']}) in the popup:"]
        for i in st["items"]:
            lines.append(f"{i['n']}. {i['title'] or '(untitled)'} — {i['source']}")
        lines += ["", "Ask the user which numbers to keep (they may also click them in the popup)."]
        lines += [f"note: {n}" for n in out["notes"]]
        return "\n".join(lines)

    @mcp.tool()
    def show_references_from_pages(subject: str, pages: list[str], count: int = 12, per_page: int = 3) -> str:
        """Show the main images of web pages, numbered, in a popup on the user's screen. The default way in.

        Use your own web search first ("Darth Vader helmet reference", "Darth Vader costume"), then
        pass the 4-10 most promising result URLs here: wiki and fandom pages, museum and collection
        pages, articles, galleries, product pages. Direct image URLs work too. The server reads each
        page's preview image (og:image) and its largest pictures, skipping icons and logos.
        `subject` is a short label for the set ("Darth Vader"); `count` is how many to show (1-20);
        `per_page` caps images taken from one page (1-6). Then ask which numbers to use and wait.
        """
        return shown(do_pages(subject, pages, count, per_page), "Search again and pass other pages.")

    @mcp.tool()
    def search_references(subject: str, queries: list[str] | None = None, count: int = 12, provider: str = "auto") -> str:
        """Search image libraries directly and show the results, numbered, in a popup on the user's screen.

        Use this when you have no web search of your own, or for real-world subjects where openly
        licensed photos are best (animals, buildings, vehicles, historical objects). `subject` is a
        short label ("Samurai armor"); `queries` are 1-4 specific searches. `count` is 1-20.
        `provider`: "auto" (Brave if the user configured a key, else Wikimedia Commons + Openverse,
        which need no key), "brave", "wikimedia", "openverse" or "wikimedia+openverse".
        Then ask the user which numbers to use and wait for their reply.
        """
        return shown(do_search(subject, queries or [subject], count, provider), "Try different queries.")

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
    elif args[:1] == ["pages"] and len(args) >= 3:
        out = do_pages(args[1], args[2:])
        print(json.dumps({"items": len(out["state"]["items"]), "notes": out["notes"]}, indent=1))
    elif args[:1] == ["save"] and len(args) >= 3:
        print(json.dumps(do_save(args[2], args[1]), indent=1))
    elif args[:1] == ["close"]:
        do_close()
    else:
        build_server().run()


if __name__ == "__main__":
    main()
