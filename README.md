# The Shelf 📚

Monthly curated page + self-driving pipeline. An editorial cream-and-gold
web app (Cormorant Garamond, forest-green hero panels) that curates **new
releases across the reader's interests — the book brew, any genre or topic;
a fresh install starts with three romance ones — sport romance, romantasy &
contemporary romance — at up to 12 picks an issue** — for one reader, every 1st of
the month: fetch → Goodreads new releases → Goodreads reference → filter → OpenRouter curation → build → serve. Five sections — **Home**
(the reading-now card, the issue line with its progress bar, the month's picks, the book brew widget with each
interest's dial, a list of anticipation countdown cards),
**My Shelf**, **Series**, **Finished Brews** and **Settings**; on a phone the sections sit in a bar at the bottom of the screen.

## What's inside

| Path | Purpose |
|---|---|
| `pipeline/` | fetch.py / releases.py / reference.py / filter.py (+ screens.py) / curate.py / build.py + `taste-prompt.md` (the curator's brief) |
| `container/` | server.py (web UI + settings API + scheduler) and Dockerfile |
| `templates/` | Unraid Community Applications template (`my-the-shelf.xml`) + icon |
| `.lavish/assets/` | the design's art — the seasonal coffee illustrations |
| `pipeline/design/` | the live design (`app.html` + `support.js` + vendored React + the home-screen manifest and icons) |
| `compose.yaml` | Unraid-friendly compose (port 8787, appdata volumes) |

## Deploy on Unraid

**Apps → Settings → Custom repositories →** add
`https://github.com/adorablebrillo/the-shelf` → search "The Shelf" → Install.
Then open `http://[unraid-ip]:8787` → **shelf settings** → paste your OpenRouter
key, pick a model, save. It runs the 1st of every month at 09:00 (TZ) and
rebuilds the page.

After a restart or an update the page is back within seconds: the server first
builds it from saved data only (cached covers and synopses), opens port 8787,
and then runs the full build — new cover and synopsis lookups — in the
background. The page updates when that full build ends.

A restart in the middle of a run never leaves the shelf stuck: settings then
says **stopped by a restart**, and **curate now** works again at once. A stage
that runs past its 25-minute limit is stopped, and the run ends as failed. If
the 1st-of-month run comes due before a key is saved, it starts within a
minute of saving the key that day.

Full steps: [`UNRAID-INSTALL.md`](UNRAID-INSTALL.md)

## Install it on your phone

The page is also a home-screen app: its own gold **S** icon and the name
"The Shelf", opening full-screen with no browser chrome.

1. On the phone, open the shelf's address in **Safari**
   (`http://[unraid-ip]:8787`).
2. Tap **Share → Add to Home Screen**, then **Add**.
3. Open it from the home screen — it launches full-screen, no browser
   chrome. The page opens in Daylight, the cream look. Settings → Shelf →
   The evening café switches it to Evening, a dark look for reading at
   night, or to Follow my device, which uses the phone's dark mode; the
   choice stays on that phone. Android tints the bar the masthead green of
   the look (`theme-color`).

iOS only gives a true full-screen app when it is installed from Safari — keep
browsing day-to-day in Chrome if you like, the icon is independent of the
browser. The app points at the same LAN address, so it keeps working across
redeploys (the `/config` volume survives every image update).

## Bring your own data

This repo ships **blank** — no reader data in the tree or the image. A deployed
shelf keeps its reader data on the config volume (`/config`):

| File | What it is |
|---|---|
| `library.json` · `sequels.json` | the series you're in and their next books |
| `seed-reads.json` | your starting library + taste profile |
| `taste-prompt.md` | the curator's brief for your shelf |
| `added-books.json` | books you added yourself with **+ add a book** on My Shelf or Finished Brews, or imported from Goodreads (**settings → Import**); the app writes it |

Every run resolves these volume-first (a boot seeder copies them in once, only
from non-blank sources, and never overwrites). A fresh install stays blank until
you bring your own data.

## How it works

1. **fetch** — Apple Books only: a query per interest's search words (interests.json — the book brew; a typed interest gets its words suggested once) + a query per author (the authors of every series you track + the authors you watch — **settings → Authors**), then each book's real publisher, language and audiobook availability read from its page
   **releases** — then each interest's Goodreads new-release list (a Kindle book Apple Books does not sell), and for a best-ever interest the genre's most-shelved books (the well-known titles Apple's keyword search misses): the unseen books are looked up on Apple Books first and read from their own Goodreads page otherwise, with the usual proof for small publishers (4.0+ from 100 readers); best-effort, so a Goodreads failure leaves the run on Apple alone
2. **filter** — the reader's hard rules (M/F only, dark romance & dark academia welcome, spice 3–5, a widening pool, trad-pub first) and **your shelf's verdicts**: not-for-me and already-read books never come back; every run reports how many candidates your shelf excluded
3. **curate** — one curation call per run, up to three when a thin interest widens (`taste-prompt.md` + an interests block the request carries) → up to her picked count of books, split across the interests by dial (floor two per interest; thin interests widen 30→60→90 days before being dropped; a best-ever interest takes any date, rated 4.0+; a topic interest keeping the baby's birth month and year is asked for that age's stage — 0–3 to 25–36 months), hooks, top pick, MMC vibe scores
4. **build** — injects the month into the approved template → `index.html`; every book the page renders also carries a **real synopsis** — its Goodreads page (title + author lookup), Apple's description as fallback, and an honest line when neither has one — cached on the data volume, so a book is looked up once and rebuilds never refetch (a book that took Apple's copy only because Goodreads did not answer is asked again on a later build); every book also carries a small **goodreads ↗** link, in a new tab, for more than the blurb says: it opens the book's own Goodreads page when the shelf is sure of it (the page the blurb lookup matched by title and author, found for books already cached one search per book within the same time budget, or the Book Id of a Goodreads import, which wins), and a Goodreads search for its title and author otherwise
5. **serve + schedule** — Python-stdlib server, settings in `/config`, cron in-container; it also answers the **+ add a book** search (Apple Books and Goodreads: a Kindle-only book Apple lacks is listed from Goodreads, tagged *on Goodreads*, and keeps its Goodreads id) on My Shelf and Finished Brews and keeps those books in `/config/added-books.json`, which every build ships; **settings → Import** reads your Goodreads export file, shows what comes in, and imports it into the same file

No Node, no pip installs, no databases. The whole thing is stdlib Python.
