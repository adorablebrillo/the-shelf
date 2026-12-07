#!/usr/bin/env python3
"""The upright iPad gets a wide phone layout, and the masthead is one slim line.

Intent — the approved phone-and-iPad plan, part 2 (iPad layout), with the
reader's answers: on an iPad held upright (744 to 1032 px) the bottom bar
stays, Home uses two columns and a Finished Brews shelf holds 5 books
(question 3, answer A; tests/archive_bookcase.py owns the 5, this test checks
they fit); on the phone and the upright iPad the green masthead
is one slim line, THE SHELF, the issue and the season drink, about 64 px
(question 4, answer A); no card is stretched past its content, the first
visit's scenes included. Before, 744 px got one stretched column, 820 px an
empty reading-now card 878 px tall beside the season goal, 1024 px the laptop
side panel, every iPad 3 books a shelf, and the masthead was 203 to 211 px.

It opens the page as a touch screen at an iPhone (390 x 844), the iPad mini
upright (744 x 1133), the iPad upright (820 x 1180), the 13-inch iPad upright
(1024 x 1366) and the iPad sideways (1180 x 820, which keeps the side panel
and 6 books a shelf), with one book on My Shelf and five read this season, so
the season goal's receipt is taller than the reading-now card. Then it walks
the first visit's doorway, counter, order and tasting flight at the three
upright iPad sizes.

Run: python3 tests/ipad_layout.py http://127.0.0.1:8811
Serve a made-up shelf with at least six books (see verify-the-shelf). The
test saves nothing: it answers /api/state, /api/interests' first-visit flag
and the flight itself. Requires Python Playwright and Chromium; set
CHROME_PATH when Playwright's own Chromium is not installed.
"""
import json
import os
import sys
import time

from playwright.sync_api import sync_playwright

url = sys.argv[1].rstrip('/')

# The plan's "about 64 px" slim line, with room for the iPhone's 6 px frame.
SLIM = 72
# A card is stretched when this much of it lies below its own content.
SLACK = 32
# (width, height, the layout this size must get)
SIZES = [(390, 844, 'phone'), (744, 1133, 'ipad'), (820, 1180, 'ipad'),
         (1024, 1366, 'ipad'), (1180, 820, 'laptop')]
FLIGHT = {'books': [
    {'id': f'flightbook{i}--wrenhollis', 'title': f'Flight Book {i}', 'author': 'Wren Hollis', 'cover': '',
     'date': '2025-03-01', 'genre': 'Romance', 'appleId': str(i), 'url': '', 'rating': 4.5, 'rating_count': 500,
     'interest': 'romantasy', 'label': 'Romantasy'} for i in range(6)], 'short': []}

# The space between a box's last drawn content and its own bottom edge.
SLACK_OF = """(el) => {
  const box = el.getBoundingClientRect(); let bottom = box.top;
  for (const d of el.querySelectorAll('*')) {
    const r = d.getBoundingClientRect();
    if (r.height && getComputedStyle(d).position !== 'absolute') bottom = Math.max(bottom, r.bottom);
  }
  const cs = getComputedStyle(el);
  return box.bottom - bottom - parseFloat(cs.paddingBottom) - parseFloat(cs.borderBottomWidth);
}"""

HOME = """() => {
  const q = s => document.querySelector(s), shown = s => { const e = q(s); return !!e && e.getBoundingClientRect().height > 0; };
  const cols = s => getComputedStyle(q(s)).gridTemplateColumns.split(' ').length;
  const line = ['sidemark', 'sideissue', 'sideseason'].map(m => q(`[data-m=${m}]`).getBoundingClientRect());
  return {bottombar: shown('[data-m=bottomnav]'), sidenav: shown('[data-m=sidenav]'),
          masthead: q('[data-m=side]').getBoundingClientRect().height,
          lineTops: line.map(r => Math.round(r.top + r.height / 2)),
          home: cols('[data-m=toprow]'), picks: cols('[data-m=picksgrid]'),
          season: q('[data-m=season]').getBoundingClientRect().height,
          sideways: document.documentElement.scrollWidth > innerWidth};
}"""


def launch(p):
    options = {'headless': True}
    if os.environ.get('CHROME_PATH'):
        options['executable_path'] = os.environ['CHROME_PATH']
    return p.chromium.launch(**options)


def touch(browser, width, height):
    ctx = browser.new_context(viewport={'width': width, 'height': height}, has_touch=True,
                              is_mobile=True, reduced_motion='reduce')
    return ctx, ctx.new_page()


with sync_playwright() as p:
    browser = launch(p)
    try:
        for width, height, layout in SIZES:
            tag = f'{width}x{height}'
            ctx, page = touch(browser, width, height)
            page.goto(url, wait_until='networkidle')
            books = page.evaluate('() => window.SHELF_DATA.books.map(b => b.id)')
            assert len(books) >= 6, f'the served shelf needs six books: {books}'
            now = int(time.time() * 1000)
            state = json.dumps({'v': 2, 'days': {}, 'stamps': {}, 'reading': {},
                                'states': {books[0]: {'s': 'want', 't': now},
                                           **{b: {'s': 'read', 't': now} for b in books[1:6]}}})
            page.route('**/api/state', lambda route: route.fulfill(body=state, content_type='application/json'))
            page.reload(wait_until='networkidle')
            page.wait_for_timeout(400)
            got = page.evaluate(HOME)
            assert not got['sideways'], f'{tag}: the page scrolls sideways'

            if layout == 'laptop':
                assert got['sidenav'] and not got['bottombar'], f'{tag}: the side panel is gone: {got}'
            else:
                assert got['bottombar'] and not got['sidenav'], f'{tag}: no bottom bar: {got}'
                assert got['masthead'] <= SLIM, f'{tag}: the masthead is {got["masthead"]:.0f} px, not one slim line'
                assert max(got['lineTops']) - min(got['lineTops']) <= 8, \
                    f'{tag}: THE SHELF, the issue and the season drink are not on one line: {got["lineTops"]}'
                print(f'PASS {tag}: bottom bar, masthead one line of {got["masthead"]:.0f} px', flush=True)
            if layout != 'phone':
                assert got['home'] == 2 and got['picks'] == 2, f'{tag}: Home is not in two columns: {got}'
                print(f'PASS {tag}: Home in two columns', flush=True)
                # beside the season goal, which its receipt makes tall
                assert got['season'] > 500, f'{tag}: the season goal is not tall enough to test the stretch: {got}'
                slack = page.evaluate(SLACK_OF, page.locator('[data-m=readnow] > div').element_handle())
                assert slack <= SLACK, f'{tag}: the reading-now card is stretched {slack:.0f} px past its content'
                print(f'PASS {tag}: the reading-now card ends {slack:.0f} px below its content', flush=True)

            bar = '[data-m="sidenav"]' if layout == 'laptop' else '[data-m="bottomnav"]'
            page.locator(f'{bar} button').filter(has_text='Finished Brews').first.tap()
            page.wait_for_selector('.arc-row')
            fits = page.evaluate("""() => [...document.querySelectorAll('.arc-row')].every(r => {
              const row = r.getBoundingClientRect();
              return [...r.querySelectorAll('.arc-bk')].every(b => b.getBoundingClientRect().right <= row.right + 0.5); })""")
            assert fits, f'{tag}: a book runs past the end of its shelf'
            assert not page.evaluate('() => document.documentElement.scrollWidth > innerWidth'), \
                f'{tag}: Finished Brews scrolls sideways'
            print(f'PASS {tag}: every Finished Brews book fits its shelf', flush=True)
            ctx.close()

        # The first visit, at each upright iPad size.
        for width, height, layout in SIZES:
            if layout != 'ipad':
                continue
            tag = f'{width}x{height}'
            ctx, page = touch(browser, width, height)

            def interests(route):
                if route.request.method == 'POST':
                    return route.fulfill(json={'ok': True, 'need_survey': False, 'catalog': [], 'split': []})
                j = route.fetch().json()
                j.update(need_survey=True, surveyed=None, first_visit=True)
                route.fulfill(json=j)

            page.route('**/api/interests', interests)
            page.route('**/api/flight', lambda r: r.fulfill(json=FLIGHT))
            page.route('**/api/status', lambda r: r.fulfill(json={'key_set': False, 'model': None}))
            page.goto(url, wait_until='networkidle')

            def scene(name, cards):
                page.wait_for_timeout(300)
                assert not page.evaluate('() => document.documentElement.scrollWidth > innerWidth'), \
                    f'{tag} {name}: the scene scrolls sideways'
                for i, card in enumerate(page.locator(cards).element_handles() if cards else []):
                    slack = page.evaluate(SLACK_OF, card)
                    assert slack <= SLACK, f'{tag} {name}: card {i + 1} is stretched {slack:.0f} px past its content'
                print(f'PASS {tag} {name}: no sideways scroll' + (', no stretched card' if cards else ''), flush=True)

            page.get_by_role('button', name='Step inside').wait_for()
            scene('doorway', '#shelf-visit figure')
            page.get_by_role('button', name='Step inside').click()
            page.get_by_text('What are you bringing in today?').wait_for()
            scene('counter', '#shelf-visit .choices > *')
            page.get_by_role('button', name='Start with nothing').click()
            page.wait_for_selector('#shelf-survey.visit')
            # her order is a form of chips and fields, with no cards
            scene('your order', None)
            for _ in range(4):
                page.locator('#shelf-survey').get_by_role('button', name='next').click()
            page.locator('#shelf-survey').get_by_role('button', name='save my order').click()
            page.wait_for_selector('#shelf-visit .bk')
            scene('tasting flight', '#shelf-visit .bk')
            ctx.close()
        print('OK')
    finally:
        browser.close()
