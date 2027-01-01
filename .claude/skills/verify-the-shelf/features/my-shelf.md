# My Shelf

## Sub-features

- An armchair reader appears below the empty-state instructions, or beside the heading when My Shelf has a want-marked book (hidden below 380px wide).
- The hold shelf at the top: up to five want books, numbered in her order, each with ▲ ▼, **put back** and its mark; **hold** on a row below adds one (the button is gone while five are held). The rest follow under *The rest of your TBR list · N*.
- The TBR list: every book marked *want*, the reading-now book starred first.
- The verdict row on every row: reading now · want · read · loved · not for me (pressing the lit mark takes it off).
- **+ add a book**: Apple Books and Goodreads search (Goodreads rows carry an *on Goodreads* tag), then a verdict files the found book as an added book.
- Out now in your series: released, unread volumes, markable in place.

## How to get to it (user POV)

Tap **My Shelf** in the section bar (the phone's bottom bar shows the want count).

## Driving it with chrome-devtools-axi

- Mark a pick want on Home, open My Shelf, click `reading now — <title>`; the book takes the first spot with its star.
- Press `hold <title> — put it on the hold shelf` on rows, then `move <title> up to number N`: the order shows in `hold.ids` in `reader-state.json`, and a second fresh browser shows the same order. `python3 tests/hold_shelf.py <url>` drives the whole flow, Home's offer and the 44 px floor at 390, 820 and 1180.
- Press the lit mark again (it reads `reading now — <title> (press again to take the mark off)`): the book drops back to plain want.
- The add-a-book search hits Apple Books and Goodreads over the network (Goodreads often answers its bot challenge to a plain client: the search then lists Apple's rows alone); with the dead-proxy launch it fails honestly (`The shelf server did not answer — try again.` is the offline-shaped error). Verify added books by seeding `added-books.json` in the scratch cfg before the build instead.

## Gotchas

- `reading now` is *want* plus a flag — it never appears in `states` alone; check `reading` in `reader-state.json`.
- A want-marked series volume files here too (its row's series line names the series and volume).
