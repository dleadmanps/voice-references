// SPDX-License-Identifier: GPL-3.0-or-later
// Run: node tests/model.test.mjs  (loads the QML JS library outside Quickshell)
import { readFileSync } from "node:fs"
import assert from "node:assert/strict"

const src = readFileSync(new URL("../Model.js", import.meta.url), "utf8").replace(".pragma library", "")
const Model = new Function(src + "; return { parseState, toggle, columnsFor, thumbAllowed }")()
const cache = "/home/u/.cache/voice-references"
const ok = `${cache}/sessions/s1/01.jpg`

const st = Model.parseState(JSON.stringify({
  open: true, session: "s1", subject: "<b>Vader</b>",
  items: [
    { n: 1, title: '<img src="https://tracker.invalid/x">Helmet', source: "a.com", thumb: ok },
    { n: 2, title: "bad path", thumb: "/etc/passwd" },
    { n: 3, title: "escape", thumb: `${cache}/sessions/../../x/03.jpg` },
    { n: 1.5, title: "fraction", thumb: ok },
  ],
}), cache)
assert.equal(st.items.length, 1)
assert.equal(st.items[0].thumb, "file://" + ok)
assert.equal(st.open, true)
// Markup is kept as literal text (the QML renders it with Text.PlainText).
assert.ok(st.items[0].title.startsWith("<img"))

assert.equal(Model.parseState("not json", cache).open, false)
assert.equal(Model.parseState(JSON.stringify({ open: true, items: [] }), cache).open, false)
assert.deepEqual(Model.toggle([1, 2], 2), [1])
assert.deepEqual(Model.toggle([1], 3), [1, 3])
assert.equal(Model.columnsFor(12), 4)
assert.equal(Model.columnsFor(3), 3)
console.log("model tests passed")
