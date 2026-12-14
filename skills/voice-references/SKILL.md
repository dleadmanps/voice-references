---
name: voice-references
description: Pull reference images when the user names something real as inspiration — a character, film, game, creature, vehicle, building, place, product, era or art style ("inspired by Darth Vader", "like a Porsche 911", "Ghibli-style forest"). Shows numbered images in a popup; the user picks by voice ("use 1, 2 and 4") and the picks are saved to the project's references/ folder for later generation. Also for "pull references for X", "show me reference images", and replies that pick numbers from an open reference popup.
---

# Voice References

The user often dictates (Superwhisper and similar tools type their speech into
the terminal), so messages arrive as natural speech. When they name something
that exists in real life as inspiration for what you are making, get references
before designing.

## References come first

When a message names a real reference, **the reference popup is your first
action**, before you create, model, generate, write or change anything for that
request: no files, scenes, assets, code or tool runs that produce the work.
Planning in your head is fine; building is not. Show the references, ask for
picks, and stop. Only after the user has picked (or said "skip references" / "no
references") do you start creating, using their picks.

This applies mid-task too: if the user names a new real reference while you are
already building ("make the houses like the ones in Skyrim"), pause the build,
show the popup, wait for picks, then continue.

## When to search

Search when the message names a **real, specific** thing as a look or
inspiration for the work: a named character, franchise, film, artist, style,
vehicle model, landmark, animal, historical period, real product.

Don't search for generic words ("a sword", "a tree", "make it blue"), for things
already referenced in this session, or when the user says "no references". If it
is unclear whether they want images ("kind of like Halo, I guess"), ask in one
line instead of searching.

## How

1. **Find pages with your own web search** (the agent's built-in search, e.g.
   Claude Code's WebSearch). Run 1–3 searches that cover what they meant:
   `"Darth Vader helmet reference"`, `"Darth Vader full costume"`. For a mix
   ("Vader but samurai"), search each side.
2. Call `show_references_from_pages` with:
   - `subject`: short label for the set ("Darth Vader").
   - `pages`: the 4–10 most promising result URLs — wiki and fandom pages,
     museum and collection pages, articles, galleries, product pages. Skip
     shopping-search, social and login pages.
   - `count`: 8–12 by default.
   If you have **no web search tool**, or the subject is a plain real-world thing
   where openly licensed photos are best (animals, buildings, vehicles, historic
   objects), call `search_references` instead with `subject` and 1–4 `queries`.
   It needs no key (Wikimedia Commons + Openverse; Brave if the user set one up).
3. Reply in one or two short lines: how many are showing and ask which numbers
   to use. **Then stop and wait.** The popup stays up and doesn't take focus, so
   their dictated answer comes back to you as the next message. If few images
   came back, say so and offer to search again.
4. When they answer with numbers ("one, two and four", "the first three",
   "1 2 4", "the ones I clicked"), call `save_references` with
   `project_dir` = the current project root and `picks` = the numbers (or no
   picks for the clicked ones). Convert spoken numbers and ranges yourself
   ("first three" → [1, 2, 3]). If they want different images ("none, try darker
   armor"), search again. To drop the popup, call `close_references`.
5. Use the saved files: `Read` the images to actually look at them before you
   model, texture or describe anything from them. `references.json` beside them
   lists each image's source page and license.

## Notes

- Nothing needs an API key. Pages from your web search give the best results
  for pop culture; Wikimedia Commons and Openverse give openly licensed photos.
  Brave Image Search is an optional extra the user can configure.
- Some sites refuse automated requests; the tool skips them and says so.
- References are for inspiration. If the work will be published or sold, don't
  reproduce a copyrighted character or design one-to-one (and don't feed one
  straight into an image-to-3D tool); take shapes, mood and materials and make
  something original. Mention this once when the subject is a protected
  character or brand.
- Images are saved under `<project>/references/<subject>/`; numbering continues
  if the same subject is saved again.
