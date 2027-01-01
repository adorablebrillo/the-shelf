#!/usr/bin/env python3
"""The Reading slip in the book card.

Intent — the approved plan's No. 8: the book card of a book with reading days
shows the Reading slip, one stamp for each logged day and a total ("9 reading
days over 3 weeks"). For a book she is reading, Where I am is optional: she
marks her place in quarters, a cup fills to match, and the slip estimates the
reading days left at her pace. One tap on Home still logs a reading day.

Drives the made-up shelf served by verify-the-shelf. It writes marks, reading
days and a place into the served shelf's `reader-state.json` — and a reading
day cannot be taken back over the API — so run it against a scratch volume
only, seeded with `seed-demo.py <cfg> <root> --surveyed`, and delete
`reader-state.json` between runs.

Run: python3 tests/reading_slip.py http://127.0.0.1:8811
Requires Python Playwright and a locally installed Chromium browser. Set
CHROME_PATH when Playwright's own Chromium is not installed.
"""
import json
import os
import sys
import time
import urllib.request
from datetime import date

from playwright.sync_api import sync_playwright

URL = sys.argv[1].rstrip('/')
API = URL + '/api/state'
NOW_MS = int(time.time() * 1000)

READING = ('thepenaltybox--rubycalder', 'The Penalty Box')
FINISHED = ('slipstream--nadiakerr', 'Slipstream')
READING_DAYS = ['2026-12-14', '2026-12-15', '2026-12-17', '2026-12-20', '2026-12-21',
                '2026-12-24', '2026-12-27', '2026-12-28', '2026-12-29']
FINISHED_DAYS = ['2026-12-02', '2026-12-05', '2026-12-06', '2026-12-09', '2026-12-12']
# the touch screens the app must fit, then the desktop
SIZES = ((390, 844, True), (820, 1180, True), (1180, 820, True), (1280, 900, False))


def post(payload):
    req = urllib.request.Request(API, data=json.dumps(payload).encode(),
                                 headers={'Content-Type': 'application/json'}, method='POST')
    return json.loads(urllib.request.urlopen(req, timeout=10).read().decode())


def get():
    return json.loads(urllib.request.urlopen(API, timeout=10).read().decode())


def slip(page):
    return page.evaluate("""() => {
      const box = document.querySelector('[role=dialog] [data-m="slip"]');
      if (!box) return null;
      const txt = (s) => { const e = box.querySelector(s); return e ? e.textContent.trim() : ''; };
      return {stamps: [...box.querySelectorAll('.slip-stamp')].map(x => x.textContent.trim()),
              blanks: box.querySelectorAll('.slip-blank').length,
              start: txt('.slip-start'), total: txt('.slip-total'),
              where: txt('.slip-where'), left: txt('.slip-left'),
              fill: (box.querySelector('.slip-fill') || {style: {}}).style.height || ''};
    }""")


def small_controls(page):
    """The slip's own controls keep the 44 px floor on every screen."""
    return page.evaluate("""() => [...document.querySelectorAll('[role=dialog] .slip-btn, [role=dialog] .slip-q')]
      .filter(b => b.getBoundingClientRect().height < 44 || b.getBoundingClientRect().width < 44)
      .map(b => b.textContent.trim())""")


post({'states': {READING[0]: {'s': 'want', 't': NOW_MS}, FINISHED[0]: {'s': 'read', 't': NOW_MS}},
      'reading': {READING[0]: {'s': True, 't': NOW_MS}},
      'days': {READING[0]: READING_DAYS, FINISHED[0]: FINISHED_DAYS}})

with sync_playwright() as p:
    browser = p.chromium.launch(executable_path=os.environ.get('CHROME_PATH') or None)
    for n, (width, height, touch) in enumerate(SIZES):
        post({'place': {READING[0]: {'s': None, 't': int(time.time() * 1000)}}})
        page = browser.new_page(viewport={'width': width, 'height': height}, has_touch=touch, is_mobile=touch)
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(URL)

        # (1) Home's reading-now row opens the book card, and its slip holds one
        # stamp for each logged day and the total
        page.get_by_label('open the reading slip for ' + READING[1]).click()
        page.locator('[role=dialog] [data-m="slip"]').wait_for()
        s = slip(page)
        assert s['stamps'] == ['14 Dec', '15 Dec', '17 Dec', '20 Dec', '21 Dec', '24 Dec', '27 Dec', '28 Dec', '29 Dec'], s
        assert s['blanks'] == 3, s
        assert s['start'].startswith('Started 14 Dec'), s
        assert s['total'] == '9 reading days over 3 weeks', s
        assert s['where'] == '', s
        assert page.locator('[role=dialog] .arc-card-now').text_content().strip() == 'Reading now'

        # (2) Where I am: she marks half way and the cup fills to match;
        # (3) the slip estimates the days left at her pace
        page.get_by_role('button', name='Where I am').click()
        page.wait_for_function("() => document.activeElement && document.activeElement.classList.contains('slip-q')")
        page.get_by_label('I am half way through ' + READING[1]).click()
        page.locator('[role=dialog] .slip-where').wait_for()
        s = slip(page)
        assert s['where'] == 'About half way', s
        assert s['left'] == 'At this pace, about 9 more reading days.', s
        assert s['fill'] == '50%', s
        assert not small_controls(page), small_controls(page)
        page.get_by_label('I am a quarter through ' + READING[1]).click()
        page.wait_for_function("() => document.querySelector('.slip-left').textContent.includes('27')")
        assert get()['place'][READING[0]]['s'] == 1
        page.get_by_role('button', name='Done').click()
        # focus comes back to Where I am, so Escape still shuts the card
        page.wait_for_function("() => document.activeElement && document.activeElement.id === 'slip-where'")
        page.keyboard.press('Escape')
        page.locator('[role=dialog]').wait_for(state='detached')

        # a finished book's card in Finished Brews shows its stamps, and no place
        page.evaluate("() => [...document.querySelectorAll('button')].find(b => /finished brews/i.test(b.textContent)).click()")
        book = page.locator('[data-arc-book="%s"]' % FINISHED[0])
        book.wait_for()
        book.scroll_into_view_if_needed()
        book.click()
        page.locator('[role=dialog] [data-m="slip"]').wait_for()
        s = slip(page)
        assert s['stamps'] == ['2 Dec', '5 Dec', '6 Dec', '9 Dec', '12 Dec'], s
        assert s['total'] == '5 reading days over 2 weeks', s
        assert page.get_by_role('button', name='Where I am').count() == 0
        page.keyboard.press('Escape')

        assert not errors, errors
        print('reading slip at %d px: ok' % width)
        page.close()

    # (4) one tap on Home still logs a reading day, and the slip shows it
    page = browser.new_page(viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True)
    page.goto(URL)
    page.get_by_label('log a reading day today for ' + READING[1]).click()
    today = date.today().isoformat()
    for _ in range(50):
        if today in get()['days'].get(READING[0], []):
            break
        time.sleep(0.1)
    assert today in get()['days'][READING[0]]
    page.get_by_label('open the reading slip for ' + READING[1]).click()
    page.locator('[role=dialog] [data-m="slip"]').wait_for()
    assert len(slip(page)['stamps']) == 10, slip(page)
    print('one tap on Home logs a day the slip shows: ok')
    browser.close()
