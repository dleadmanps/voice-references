---
name: voice-references
description: Pull reference images when the user names something real as inspiration — a character, film, game, creature, vehicle, building, place, product, era or art style ("inspired by Darth Vader", "like a Porsche 911", "Ghibli-style forest"). Shows numbered images in a popup; the user picks by voice ("use 1, 2 and 4") and the picks are saved to the project's references/ folder for later generation. Also for "pull references for X", "show me reference images", and replies that pick numbers from an open reference popup.
---

# Voice References

The user often dictates (Superwhisper and similar tools type their speech into
the terminal), so messages arrive as natural speech. When they name something
that exists in real life as inspiration for what you are making, get references
before designing.

## When to search

Search when the message names a **real, specific** thing as a look or
inspiration for the work: a named character, franchise, film, artist, style,
vehicle model, landmark, animal, historical period, real product.

Don't search for generic words ("a sword", "a tree", "make it blue"), for things
already referenced in this session, or when the user says "no references". If it
is unclear whether they want images ("kind of like Halo, I guess"), ask in one
line instead of searching.

## How

1. Call `search_references` with:
   - `subject`: short label for the set ("Darth Vader").
   - `queries`: 1–4 concrete image searches covering what they meant, e.g.
     `["Darth Vader helmet", "Darth Vader full costume", "Darth Vader cape silhouette"]`.
     Combine subjects only when they asked for a mix ("Vader but samurai") —
     then run one query per side so both show up.
   - `count`: 8–12 by default.
2. Reply in one or two short lines: how many are showing and ask which numbers
   to use. **Then stop and wait.** The popup stays up and doesn't take focus, so
   their dictated answer comes back to you as the next message.
3. When they answer with numbers ("one, two and four", "the first three",
   "1 2 4", "the ones I clicked"), call `save_references` with
   `project_dir` = the current project root and `picks` = the numbers (or no
   picks for the clicked ones). Convert spoken numbers and ranges yourself
   ("first three" → [1, 2, 3]). If they want different images ("none, try darker
   armor"), call `search_references` again with new queries. To drop the popup,
   call `close_references`.
4. Use the saved files: `Read` the images to actually look at them before you
   model, texture or describe anything from them. `references.json` beside them
   lists each image's source page and license.

## Notes

- Results come from Brave Image Search when a key is configured, otherwise
  Openverse (openly licensed, thinner for pop culture). If a search says there is
  no key, tell the user how to add one (see the project README) and continue
  with Openverse.
- References are for inspiration. If the work will be published or sold, don't
  reproduce a copyrighted character or design one-to-one (and don't feed one
  straight into an image-to-3D tool); take shapes, mood and materials and make
  something original. Mention this once when the subject is a protected
  character or brand.
- Images are saved under `<project>/references/<subject>/`; numbering continues
  if the same subject is saved again.
