# Settings

## Sub-features

- The Shelf tab: **The evening café · the look** (Daylight, Evening, Follow my device; kept on this device as `shelf.look`, set on `<html data-look>` before the first paint; a device that will not save gets the look for the visit and a note saying so; `tests/evening_cafe.py` drives it, checks sampled frames of a reload in Chromium (and the look before the first paint), records every request the page sends, and sweeps evening contrast in every season, first visit included), then OpenRouter key, model picker, save, curate now with its status line.
- The Book brew tab: **Retake the survey** and **Visit the doorway again** (opens [the first visit](first-visit.md) with "Leave the visit" at every stop); the meter (a half-circle gauge, one arc per interest that is on, sized by its dial, the needle on the widest; it redraws with every dial change and is the same drawing as the survey's last step) above one card per interest — dial, mode, books — then never-show chips and picks per issue. The Baby development card (and any real-life card whose file already keeps a birth) has a **Follow my baby's age** switch: on, it asks for the birth month and year (`Birth month`, `Birth year` selects), saves only once both are chosen and names the age and stage; off, it clears the birth from `interests.json`. `tests/settings_baby_age.py` drives it against a served made-up shelf that has a Baby development interest. Every change saves at once.
- The Authors tab: watched authors with lanes, add and remove, the empty state.
- The Import tab: choose a Goodreads export, preview with series ticks, import (adds books + marks, no web lookups).

## How to get to it (user POV)

Tap **Settings** in the section bar. The page (not a modal) replaces the view; the nav's other sections still work.

## Driving it with chrome-devtools-axi

- Tab order and arrow keys: click a tab, press ArrowRight/ArrowLeft; focus must follow.
- `curate now` runs the pipeline (network + a model key) — with the dead-proxy launch it fails honestly into the status line; do not treat that as a Settings bug.
- The import tab reads a real Goodreads CSV: drive it with a tiny made-up export (columns `Title,Author,Book Id,My Shelf,Date Read,Date Added`) if a task touches the import; otherwise seed `added-books.json` directly.

## Gotchas

- The settings script binds on view enter and stops its poll on leave — verify no stale status poll survives a view change (console/network should quiet down).
- The key field is a password input outside a form by design; Chrome logs a verbose DOM notice about it. That pre-existing notice is not an error.
