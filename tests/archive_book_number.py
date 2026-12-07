#!/usr/bin/env python3
"""The book card in Finished Brews names an imported book's series and number.

Intent — the reader's choice on the follow-up to the Goodreads import: a read
book whose series is known shows its series and its number in the book card,
"Mistral Harbour · book 4", the way a tracked series volume shows
"The Harbor Letters · book 3 of 3". Before, a book imported since the last
build showed only "Mistral Harbour".

Drives the made-up shelf served by verify-the-shelf. It imports one made-up
Goodreads row into the served shelf, so run it against a scratch volume only,
seeded with `seed-demo.py <cfg> <root> --surveyed` before launch.

Run: python3 tests/archive_book_number.py http://127.0.0.1:8811
Requires Python Playwright and a locally installed Chromium browser. Set
CHROME_PATH when Playwright's own Chromium is not installed.
"""
import json
import os
import sys
import urllib.request

from playwright.sync_api import sync_playwright

URL = sys.argv[1].rstrip('/')
FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'pipeline', 'testdata', 'goodreads-export.csv')
BOOK_ID = 'thetideclock--wrencalloway'

# the real export's header row, then one made-up book: volume 4 of a series
with open(FIXTURE, encoding='utf-8') as f:
    HEADER = f.readline().rstrip('\n')
ROW = ('70000001,"The Tide Clock (Mistral Harbour, #4)",Wren Calloway,"Calloway, Wren",,,,4,4.1,'
       'Made Up Press,Paperback,300,2026,2026,2026/12/01,2026/11/20,,,read,,,,1,0')


def import_row():
    body = json.dumps({'text': HEADER + '\n' + ROW + '\n', 'dry': False, 'track': ['Mistral Harbour']}).encode()
    req = urllib.request.Request(URL + '/api/import/goodreads', data=body,
                                 headers={'Content-Type': 'application/json'}, method='POST')
    res = json.loads(urllib.request.urlopen(req, timeout=15).read().decode())
    # a second run finds the mark already there: the import never changes it
    assert res.get('ok') and (res['counts']['read'] == 1 or res['already'] == 1), res


import_row()
with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get('CHROME_PATH') or None)
    for width, height in ((390, 844), (1280, 900)):
        page = browser.new_page(viewport={'width': width, 'height': height})
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(URL)
        page.evaluate("() => [...document.querySelectorAll('button')].find(b => /finished brews/i.test(b.textContent)).click()")
        book = page.locator('[data-arc-book="%s"]' % BOOK_ID)
        book.wait_for()
        book.scroll_into_view_if_needed()
        book.click()
        dialog = page.locator('[role="dialog"]')
        dialog.wait_for()
        # textContent: the card prints these lines in capitals by CSS only
        lines = page.evaluate("() => [...document.querySelectorAll('[role=dialog] .arc-card-p')].map(x => x.textContent.trim())")
        assert 'Mistral Harbour · book 4' in lines, lines
        assert not errors, errors
        print('book number in the card at %d px: ok' % width)
        page.close()
    browser.close()
