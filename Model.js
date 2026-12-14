// Voice References — state parsing for the popup.
// Copyright (C) 2026 dleadmanps
// SPDX-License-Identifier: GPL-3.0-or-later
//
// The state file is written by the MCP server, but the titles in it came from
// the open web: everything is bounded and turned into plain values here, and
// thumbnails are only ever loaded from the server's own cache folder.
.pragma library

var MAX_ITEMS = 20

function plain(value, limit) {
  var s = String(value === undefined || value === null ? "" : value)
  s = s.replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim()
  return s.length > limit ? s.slice(0, limit - 1) + "…" : s
}

function thumbAllowed(path, cacheDir) {
  if (typeof path !== "string" || cacheDir === "") return false
  var prefix = cacheDir.replace(/\/+$/, "") + "/sessions/"
  return path.indexOf(prefix) === 0 && path.indexOf("..") < 0 && /\/\d{2}\.jpg$/.test(path)
}

function emptyState() {
  return { open: false, session: "", subject: "", provider: "", items: [], picked: [] }
}

function parseState(text, cacheDir) {
  var data
  try {
    data = JSON.parse(String(text || ""))
  } catch (e) {
    return emptyState()
  }
  if (!data || typeof data !== "object") return emptyState()
  var items = []
  var raw = Array.isArray(data.items) ? data.items : []
  for (var i = 0; i < raw.length && items.length < MAX_ITEMS; i++) {
    var it = raw[i] || {}
    var n = Number(it.n)
    if (!(n >= 1 && n <= 99 && Math.floor(n) === n)) continue
    if (!thumbAllowed(it.thumb, cacheDir)) continue
    items.push({ n: n, title: plain(it.title, 80), source: plain(it.source, 40), thumb: "file://" + it.thumb })
  }
  var picked = []
  if (Array.isArray(data.picked)) {
    for (var j = 0; j < data.picked.length && picked.length < MAX_ITEMS; j++) {
      var p = Number(data.picked[j])
      if (p >= 1 && p <= 99) picked.push(p)
    }
  }
  return {
    open: data.open === true && items.length > 0,
    session: plain(data.session, 80),
    subject: plain(data.subject, 60),
    provider: plain(data.provider, 20),
    items: items,
    picked: picked
  }
}

function toggle(list, n) {
  var out = list.slice()
  var at = out.indexOf(n)
  if (at >= 0) out.splice(at, 1)
  else out.push(n)
  return out
}

function columnsFor(count) {
  if (count <= 4) return Math.max(count, 1)
  if (count <= 9) return 3
  return 4
}
