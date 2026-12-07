# The first visit

## Sub-features

- **Doorway**: the shop front (`assets/shop-warm.png`) on the side panel's green. "Step inside" walks into the door, then the inside drawing (`assets/cafe-inside.png`: the coffee counter between two bookcases, drawn from `assets/cafe-inside.svg`) inks in with one brush stroke. Reduced motion cuts straight to the counter.
- **Counter**: three choices — "Bring my Goodreads shelf" (the export-file guide in three steps, then the same preview and import as Settings › Import), "Add books by hand" (the Apple Books and Goodreads search, marked want / read / loved), or "Start with nothing".
- **Your order**: the survey in café dress, "step N of 5" under the stops bar, "save my order". It saves without starting a run.
- **Tasting flight**: `GET /api/flight` pours 9 books; each takes want / read / loved / not for me / not sure. "Pour my results" posts the marks to `/api/flight/pour`; each suggestion has "Turn it up/down", which posts `/api/interests/dial` with `{id, dial, from}`; the server refuses more than one step, off, or a dial she changed since the suggestion.
- **First issue**: the OpenRouter key field when none is saved, "Brew my first issue" (saves the key, then `/api/run`), or "Later — take me to Home".

## How to get to it (user POV)

A new install opens on it: `GET /api/interests` answers `first_visit: true` when the survey is owed and the shelf holds no marked or added book. Settings › The book brew › **Visit the doorway again** opens it on purpose, with "Leave the visit" at every stop.

## Driving it

- `seed-demo.py` writes a library and added books, so its shelf gets the survey alone. For a real first visit, seed, then delete `added-books.json` and `reader-state.json` from the scratch volume before launch.
- The flight searches Apple Books live. With the dead-proxy launch, add `no_proxy=itunes.apple.com` to the server's environment, or route `/api/flight` in the browser.
- `tests/first_visit.py` drives every stop with the writes answered in memory; it saves nothing on the server.

## Gotchas

- The visit is a plain-script layer (`#shelf-visit`); during "Your order" it hides and the survey (`#shelf-survey.visit`) shows instead.
- Flight marks are dated now, like **+ add a book**, so a read or loved flight book counts in this season's goal.
