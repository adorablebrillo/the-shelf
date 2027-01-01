#!/usr/bin/env python3
"""The hold shelf: her next five books, in her own order.

Intent — the approved plan: My Shelf opens with The hold shelf, up to five
books from her TBR list numbered in her order. Hold adds a TBR book, the
arrows move a book up or down, and every control is 44 px or more. When
nothing is reading now, Home offers hold 1 with Start it. Starting or
finishing a held book moves the next ones up, and the order reaches her other
device.

Drives the made-up shelf served by verify-the-shelf. It writes marks and a
hold order into the served shelf's `reader-state.json`, so run it against a
scratch volume only, seeded with `seed-demo.py <cfg> <root> --surveyed`, and
delete `reader-state.json` between runs.

Run: python3 tests/hold_shelf.py http://127.0.0.1:8811
Requires Python Playwright and a locally installed Chromium browser. Set
CHROME_PATH when Playwright's own Chromium is not installed.
"""
import json
import os
import sys
import time
import urllib.request

from playwright.sync_api import sync_playwright

URL = sys.argv[1].rstrip('/')
API = URL + '/api/state'
NOW_MS = int(time.time() * 1000)

# made-up picks of the verify skill's shelf: id -> title as the page prints it
TBR = [('queenofthornsanddusk--selenemarr', 'Queen of Thorns and Dusk'),
       ('lastcallatrosies--hannahbell', "Last Call at Rosie's"),
       ('thewinterguest--irisvale', 'The Winter Guest'),
       ('faceoffatmidnight--domenicpace', 'Faceoff at Midnight')]
TITLE = dict(TBR)


def post(payload):
    req = urllib.request.Request(API, data=json.dumps(payload).encode(),
                                 headers={'Content-Type': 'application/json'}, method='POST')
    return json.loads(urllib.request.urlopen(req, timeout=15).read().decode())


def get():
    return json.loads(urllib.request.urlopen(API, timeout=15).read().decode())


def server_hold(expect):
    for _ in range(40):
        ids = get().get('hold', {}).get('ids')
        if ids == expect:
            return ids
        time.sleep(0.2)
    raise AssertionError('server hold %r, expected %r' % (ids, expect))


def held_titles(page):
    return page.locator('[data-m=holdrow] p:first-child').evaluate_all(
        "ps => ps.map(p => p.firstChild.textContent.trim())")


def open_shelf(page):
    page.locator('[data-m=sidenav] button:visible, [data-m=bottomnav] button:visible').filter(has_text='My Shelf').first.click()
    page.locator('#hold-head').wait_for()


# nothing reading now; four books on her TBR list
reading = get().get('reading', {})
post({'states': {i: {'s': 'want', 't': NOW_MS} for i, _ in TBR},
      'reading': {i: {'s': False, 't': NOW_MS} for i in reading}})

with sync_playwright() as p:
    options = {'headless': True}
    if os.environ.get('CHROME_PATH'):
        options['executable_path'] = os.environ['CHROME_PATH']
    browser = p.chromium.launch(**options)
    try:
        # 1 · Hold adds a TBR book to the hold shelf, numbered in the order held
        page = browser.new_page(viewport={'width': 1280, 'height': 900}, reduced_motion='reduce')
        page.goto(URL + '/', wait_until='networkidle')
        open_shelf(page)
        assert page.get_by_text('Nothing on hold yet.').is_visible()
        order = [TBR[2][0], TBR[0][0], TBR[3][0]]
        for k, bid in enumerate(order):
            page.get_by_role('button', name='hold %s — put it on the hold shelf' % TITLE[bid]).click()
            page.wait_for_function('(n) => document.querySelectorAll("[data-m=holdrow]").length === n', arg=k + 1)
        assert held_titles(page) == [TITLE[i] for i in order], held_titles(page)
        assert page.locator('#hold-head').inner_text().upper() == 'THE HOLD SHELF · 3 OF 5'
        # a held book is not listed twice: the rest of the list holds the fourth
        assert page.locator('article[data-m=row] h3').all_inner_texts() == [TITLE[TBR[1][0]]]
        server_hold(order)
        print('hold: %r held in order, the rest lists 1' % held_titles(page), flush=True)

        # 2 · the arrows move a book; the first up and the last down are off
        rows = page.locator('[data-m=holdrow]')
        assert rows.nth(0).get_by_role('button', name='move %s up (already first)' % TITLE[order[0]]).is_disabled()
        assert rows.nth(2).get_by_role('button', name='move %s down (already last)' % TITLE[order[2]]).is_disabled()
        page.get_by_role('button', name='move %s up to number 2' % TITLE[order[2]]).click()
        order = [order[0], order[2], order[1]]
        page.wait_for_function('(t) => document.querySelectorAll("[data-m=holdrow]")[1].textContent.includes(t)',
                               arg=TITLE[order[1]])
        assert held_titles(page) == [TITLE[i] for i in order], held_titles(page)
        page.wait_for_function('(h) => document.activeElement.dataset.hold === h', arg=order[1] + '-up',
                               timeout=3000)
        assert page.get_by_role('status').filter(has_text='is now number 2').is_visible()
        server_hold(order)
        print('arrows: %r, focus stays on the moved book' % held_titles(page), flush=True)

        # 3 · the order reaches her other device (a fresh browser, no local copy)
        other = browser.new_page(viewport={'width': 1280, 'height': 900}, reduced_motion='reduce')
        other.goto(URL + '/', wait_until='networkidle')
        open_shelf(other)
        other.wait_for_function('(n) => document.querySelectorAll("[data-m=holdrow]").length === n', arg=3)
        assert held_titles(other) == [TITLE[i] for i in order], held_titles(other)
        # and a newer order made over there comes back here
        other.get_by_role('button', name='move %s down to number 2' % TITLE[order[0]]).click()
        order = [order[1], order[0], order[2]]
        server_hold(order)
        other.close()
        page.reload(wait_until='networkidle')
        open_shelf(page)
        page.wait_for_function('(t) => (document.querySelector("[data-m=holdrow]")||{}).textContent?.includes(t)',
                               arg=TITLE[order[0]])
        assert held_titles(page) == [TITLE[i] for i in order], held_titles(page)
        print('other device: the same order both ways %r' % held_titles(page), flush=True)

        # 4 · nothing reading now: Home offers hold 1 with Start it
        page.locator('[data-m=sidenav] button').filter(has_text='Home').first.click()
        offer = page.get_by_role('region', name='First on your hold shelf')
        offer.wait_for()
        assert offer.locator('h2').inner_text() == TITLE[order[0]]
        assert offer.get_by_text('Then hold 2, %s, moves up.' % TITLE[order[1]]).is_visible()
        offer.get_by_role('button', name='start reading ' + TITLE[order[0]]).click()
        card = page.get_by_role('region', name='Reading now')
        card.wait_for()
        assert card.locator('h2').all_inner_texts() == [TITLE[order[0]]]
        started, order = order[0], order[1:]
        server_hold(order)
        state = get()
        assert state['reading'][started]['s'] is True and state['states'][started]['s'] == 'want'
        print('Home: Start it began %r, the hold shelf moved up to %r' % (TITLE[started], order), flush=True)

        # 5 · finishing a held book moves the next ones up too
        open_shelf(page)
        row = page.locator('[data-m=holdrow]').first
        row.get_by_role('button', name='change the mark on %s — now want' % TITLE[order[0]]).click()
        page.get_by_role('button', name='mark %s read' % TITLE[order[0]]).click()
        order = order[1:]
        server_hold(order)
        page.wait_for_function('(n) => document.querySelectorAll("[data-m=holdrow]").length === n', arg=1)
        assert held_titles(page) == [TITLE[order[0]]]
        print('finished: the next book is hold 1 %r' % held_titles(page), flush=True)
        page.close()

        # 6 · touch screens: every hold shelf control is 44 px or more, the
        # Home offer too, and nothing overflows the page
        post({'reading': {started: {'s': False, 't': int(time.time() * 1000)}}})
        for width, height in ((390, 844), (820, 1180), (1180, 820)):
            page = browser.new_page(viewport={'width': width, 'height': height}, reduced_motion='reduce',
                                    has_touch=True, is_mobile=True)
            page.goto(URL + '/', wait_until='networkidle')
            offer = page.get_by_role('region', name='First on your hold shelf')
            offer.wait_for()
            sizes = offer.evaluate("o => [...o.querySelectorAll('button')].map(b => b.getBoundingClientRect().height)")
            open_shelf(page)
            sizes += page.evaluate("""() => [...document.querySelectorAll('[data-m=hold] button, article[data-m=row] button')]
              .flatMap(b => { const r = b.getBoundingClientRect(); return [r.height, r.width]; })""")
            assert min(sizes) >= 44, (width, min(sizes))
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            print('touch %d: %d controls at 44 px or more, no sideways scroll' % (width, len(sizes)), flush=True)
            page.close()
    finally:
        browser.close()
print('OK')
