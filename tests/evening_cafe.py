#!/usr/bin/env python3
"""The Evening Café: a dark evening look for every view.

Intent (the approved Evening Café plan): Settings has a look switch —
Daylight, Evening or Follow my device — that starts on Daylight; the choice
is kept on this device only and applies before the first paint, so a reload
never flashes the other look; Follow my device follows the device's dark
mode and changes with it; and in Evening each of the five seasons has its own
dark palette on which every line of text reaches 4.5:1 contrast.

It opens the page as a touch screen at an iPhone size (390 x 844), answers
/api/state itself (one book on My Shelf and reading now, one read, one loved,
two reading days) and fails on any POST that carries the look, so nothing is
saved to the server. The contrast sweep walks Home, My Shelf with the
add-a-book form open, Series with a full run open, Finished Brews, a book
card, the four Settings tabs and the first visit's first three stops, with
the clock set inside each season.

Run: python3 tests/evening_cafe.py http://127.0.0.1:8811 [evidence-dir]
Serve a made-up shelf (see verify-the-shelf). Requires Python Playwright and
Chromium (set CHROME_PATH when Playwright's own Chromium is not installed);
SHELF_BROWSER=webkit runs it in WebKit, the engine of Safari on an iPhone.
With an evidence dir, it writes one picture of each view in each season.
"""
import json
import os
import sys

from playwright.sync_api import sync_playwright

url = sys.argv[1].rstrip('/')
evidence = sys.argv[2] if len(sys.argv) > 2 else None
ENGINE = os.environ.get('SHELF_BROWSER', 'chromium')
FLOOR = 44
T = 1763640000000
SEASONS = [('christmas', '2026-11-20'), ('autumn', '2026-10-05'), ('winter', '2027-01-20'),
           ('spring', '2027-04-10'), ('summer', '2027-07-10')]

# When the body first appears, the head has run: the look and the body's
# colour then are what the first paint draws.
FIRST_PAINT = """(() => {
  new MutationObserver((list, obs) => { if (!document.body) return; obs.disconnect();
    window.__firstLook = {look: document.documentElement.getAttribute('data-look'),
      bg: getComputedStyle(document.body).backgroundColor}; }).observe(document, {childList: true, subtree: true});
})();"""

CONTRAST = r"""() => {
  const lum = c => { const v = c.slice(0, 3).map(x => { x /= 255; return x <= .03928 ? x / 12.92 : Math.pow((x + .055) / 1.055, 2.4); });
    return .2126 * v[0] + .7152 * v[1] + .0722 * v[2]; };
  const parse = s => { const m = s.match(/[\d.]+/g); if (!m) return null; const a = m.map(Number); return [a[0], a[1], a[2], a.length > 3 ? a[3] : 1]; };
  const stops = s => (s.match(/rgba?\([^)]*\)/g) || []).map(parse).filter(c => c[3] > 0);
  const over = (t, b) => [0, 1, 2].map(i => t[i] * t[3] + b[i] * (1 - t[3])).concat([1]);
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + .05) / (Math.min(x, y) + .05); };
  // every background painted under an element; each stop of a gradient counts and the worst one wins
  function grounds(el) {
    const layers = [];
    for (let n = el; n && n.nodeType === 1; n = n.parentElement) {
      const cs = getComputedStyle(n), c = parse(cs.backgroundColor);
      const g = cs.backgroundImage !== 'none' && !/url\(/.test(cs.backgroundImage) ? stops(cs.backgroundImage) : [];
      if (g.length) layers.push(g);
      if (c && c[3] > 0) { layers.push([c]); if (c[3] >= 1) break; }
    }
    let base = [parse(getComputedStyle(document.body).backgroundColor) || [255, 255, 255, 1]];
    for (let i = layers.length - 1; i >= 0; i--) { const next = []; for (const t of layers[i]) for (const b of base) next.push(over(t, b)); base = next.slice(0, 24); }
    return base;
  }
  const low = []; let seen = 0; const done = new Set();
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  while (walk.nextNode()) {
    const t = walk.currentNode, el = t.parentElement;
    if (!t.textContent.trim() || !el || done.has(el)) continue; done.add(el);
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    if (r.width < 2 || r.height < 2 || cs.visibility === 'hidden') continue;
    let o = 1; for (let p = el; p; p = p.parentElement) o *= +getComputedStyle(p).opacity;
    if (o < .05) continue;
    seen++;
    const fg = parse(cs.color);
    for (const b of grounds(el)) {
      const q = ratio(over([fg[0], fg[1], fg[2], fg[3] * o], b), b);
      if (q < 4.5) { low.push({text: t.textContent.trim().slice(0, 40), ratio: Math.round(q * 100) / 100, color: cs.color}); break; }
    }
  }
  return {seen, low};
}"""


def state(page):
    books = page.evaluate('() => window.SHELF_DATA.books.map(b => b.id)')
    assert len(books) >= 3, f'the served shelf needs three books: {books}'
    return json.dumps({'v': 2, 'stamps': {}, 'days': {books[0]: ['2026-11-17', '2026-11-18'], books[1]: ['2026-11-12']},
                       'states': {books[0]: {'s': 'want', 't': T}, books[1]: {'s': 'read', 't': T}, books[2]: {'s': 'loved', 't': T}},
                       'reading': {books[0]: {'s': True, 't': T}}})


def open_page(browser, scheme='light', date=None):
    ctx = browser.new_context(viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True,
                              reduced_motion='reduce', color_scheme=scheme)
    ctx.add_init_script(FIRST_PAINT)
    page = ctx.new_page()
    if date:
        page.clock.set_fixed_time(date + 'T12:00:00')
    page.goto(url, wait_until='networkidle')
    st = state(page)

    def answer(route):
        body = route.request.post_data or ''
        assert 'look' not in body and 'evening' not in body, f'the look went to the server: {body[:200]}'
        route.fulfill(body=st, content_type='application/json')
    page.route('**/api/state', answer)
    page.reload(wait_until='networkidle')
    return ctx, page


def look(page):
    return page.evaluate("() => document.documentElement.getAttribute('data-look')")


def saved(page):
    return page.evaluate("() => localStorage.getItem('shelf.look')")


def dark(rgb):
    r, g, b = [int(x) for x in rgb[rgb.index('(') + 1:rgb.index(')')].split(',')[:3]]
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255 < 0.2


def section(page, name):
    page.locator('[data-m="bottomnav"] button').filter(has_text=name).first.tap()
    page.wait_for_timeout(300)


def switch(page):
    buttons = page.locator('[data-m="lookpick"] button')
    return [(buttons.nth(i).inner_text().strip().lower(), buttons.nth(i).get_attribute('aria-pressed'),
             buttons.nth(i).bounding_box()) for i in range(buttons.count())]


def pressed(page):
    return [b[0] for b in switch(page) if b[1] == 'true']


def tap_choice(page, label):
    page.locator('[data-m="lookpick"] button').filter(has_text=label).first.tap()
    page.wait_for_timeout(200)


def body_bg(page):
    return page.evaluate('() => getComputedStyle(document.body).backgroundColor')


def shot(page, name):
    if evidence:
        page.screenshot(path=os.path.join(evidence, name + '.png'))


with sync_playwright() as p:
    options = {'headless': True}
    if ENGINE == 'chromium' and os.environ.get('CHROME_PATH'):
        options['executable_path'] = os.environ['CHROME_PATH']
    browser = getattr(p, ENGINE).launch(**options)
    try:
        # 1. A new device starts on Daylight, and the switch sits in Settings.
        ctx, page = open_page(browser)
        assert look(page) == 'day' and saved(page) is None, (look(page), saved(page))
        section(page, 'Settings')
        got = switch(page)
        assert [b[0] for b in got] == ['daylight', 'evening', 'follow my device'], got
        assert pressed(page) == ['daylight'], got
        for name, _, box in got:
            assert box['width'] >= FLOOR - .5 and box['height'] >= FLOOR - .5, f'{name} is under {FLOOR} px: {box}'
        heading = page.locator('#look-h').inner_text().lower()
        assert 'evening café' in heading, heading
        print('PASS a new device starts on Daylight; the switch has Daylight, Evening and Follow my device, each at least 44 px')
        day_bg = body_bg(page)
        shot(page, 'switch-daylight')

        # 2. Evening repaints at once and is kept on the device only.
        tap_choice(page, 'Evening')
        assert look(page) == 'evening' and saved(page) == 'evening', (look(page), saved(page))
        assert pressed(page) == ['evening'], switch(page)
        assert dark(body_bg(page)) and not dark(day_bg), (day_bg, body_bg(page))
        theme = page.evaluate("() => document.querySelector('meta[name=theme-color]').content")
        print(f'PASS Evening repaints at once ({day_bg} to {body_bg(page)}), is kept as shelf.look, theme colour {theme}')
        shot(page, 'switch-evening')

        # 3. A reload draws Evening from the first paint.
        page.reload(wait_until='networkidle')
        first = page.evaluate('() => window.__firstLook')
        assert first and first['look'] == 'evening' and dark(first['bg']), f'the first paint was not Evening: {first}'
        print(f'PASS after a reload the body first appears in Evening ({first["bg"]})')

        # 4. Follow my device follows the dark-mode setting, live and on reload.
        section(page, 'Settings')
        tap_choice(page, 'Follow my device')
        assert saved(page) == 'device' and pressed(page) == ['follow my device'], (saved(page), switch(page))
        assert look(page) == 'day', look(page)
        page.emulate_media(color_scheme='dark')
        page.wait_for_timeout(200)
        assert look(page) == 'evening', 'Follow my device did not follow the device to dark'
        page.reload(wait_until='networkidle')
        first = page.evaluate('() => window.__firstLook')
        assert first['look'] == 'evening' and dark(first['bg']), first
        page.emulate_media(color_scheme='light')
        page.wait_for_timeout(200)
        assert look(page) == 'day', 'Follow my device did not follow the device back to light'
        print('PASS Follow my device follows dark mode at once and from the first paint')

        # 5. Daylight goes back to the look of today.
        section(page, 'Settings')
        tap_choice(page, 'Daylight')
        assert look(page) == 'day' and saved(page) == 'day' and body_bg(page) == day_bg, (look(page), saved(page), body_bg(page))
        page.reload(wait_until='networkidle')
        first = page.evaluate('() => window.__firstLook')
        # Daylight's first paint is as it always was: the page's own style
        # arrives with the page, so the body is clear or parchment, never dark
        assert first['look'] == 'day' and (first['bg'] in ('rgba(0, 0, 0, 0)', day_bg)), first
        print(f'PASS Daylight is kept and the first paint is not dark ({first["bg"]})')
        ctx.close()

        # 6. Each season's evening palette: its own page colour, and 4.5:1 for every line of text.
        tints = {}
        for key, date in SEASONS:
            ctx, page = open_page(browser, date=date)
            page.evaluate("() => localStorage.setItem('shelf.look','evening')")
            page.reload(wait_until='networkidle')
            assert page.evaluate("() => document.documentElement.getAttribute('data-season')") == key
            tints[key] = body_bg(page)
            assert dark(tints[key]), (key, tints[key])
            views = []

            def sweep(name):
                page.wait_for_timeout(300)
                got = page.evaluate(CONTRAST)
                assert got['seen'] > 0, f'{key} {name}: no text found'
                assert not got['low'], f'{key} {name}: text under 4.5:1: {got["low"][:6]}'
                views.append(f'{name} ({got["seen"]})')
                shot(page, f'{key}-{name}')
            sweep('home')
            section(page, 'My Shelf')
            page.get_by_role('button', name='add a book').first.tap()
            sweep('my-shelf')
            section(page, 'Series')
            page.get_by_role('button', name='the full run').first.tap()
            sweep('series')
            section(page, 'Finished Brews')
            sweep('finished-brews')
            page.locator('.arc-cover[data-arc-book]').first.tap()
            page.wait_for_selector('.arc-sheet')
            sweep('book-card')
            page.locator('.arc-close').tap()
            section(page, 'Settings')
            for tab in ['Shelf', 'The book brew', 'Authors', 'Import']:
                page.locator('[data-m="setTabs"] [role=tab]').filter(has_text=tab).tap()
                sweep('settings-' + tab.lower().replace(' ', '-'))
            page.evaluate('() => window.SHELF_VISIT.again()')
            page.wait_for_selector('#shelf-visit')
            sweep('visit-doorway')
            page.get_by_role('button', name='Step inside').tap()
            sweep('visit-counter')
            page.locator('#shelf-visit button').filter(has_text='Start with nothing').first.tap()
            sweep('visit-order')
            print(f'PASS {key} evening on {tints[key]}: every text at 4.5:1 or more in ' + ', '.join(views), flush=True)
            ctx.close()
        assert len(set(tints.values())) == len(SEASONS), f'two seasons share an evening page colour: {tints}'
        print('PASS each of the five seasons has its own evening page colour')
        print('OK')
    finally:
        browser.close()
