#!/usr/bin/env python3
"""Every view fits a finger on a phone and an iPad.

Intent — the approved phone-and-iPad plan, part 1 (touch fit): on every touch
screen from 375 to 1366 px, every control is at least 44 x 44 px or has a hit
area that size; hover looks apply only where a pointer can hover; the page is
drawn edge to edge (viewport-fit=cover); the bottom bar labels stay on one
line; the side panel fits inside the window; and a tap that moves focus to a
heading draws no focus box. Today the 44 px floor followed the width
(700 px or less), so every iPad got 40 px verdict buttons and 17 px links.

It opens the page as a touch screen (Chromium's touch and mobile emulation,
which reports pointer: coarse and hover: none) at an iPhone (390 x 844), an
upright iPad (820 x 1180) and a sideways iPad (1180 x 820), and walks every
section: Home, My Shelf with the add-a-book form open, Series with a full run
open, Finished Brews with a book card open, and the four Settings tabs.

Run: python3 tests/touch_fit.py http://127.0.0.1:8811 [evidence-dir]
Serve a made-up shelf (see verify-the-shelf). The test never saves anything:
it answers /api/state itself with one book on My Shelf and in reading now and
one book read, so every section has controls to measure on any served build.
Requires Python Playwright and Chromium; set CHROME_PATH when Playwright's own
Chromium is not installed. With an evidence dir, it writes one picture of
each view at each size.
"""
import json
import os
import sys
import time

from playwright.sync_api import sync_playwright

url = sys.argv[1].rstrip('/')
evidence = sys.argv[2] if len(sys.argv) > 2 else None

# Apple's and WCAG 2.5.5's minimum touch target, in CSS px.
FLOOR = 44
SIZES = [(390, 844), (820, 1180), (1180, 820)]
SETTINGS_TABS = ['Shelf', 'The book brew', 'Authors', 'Import']

# A control's hit area is its box, widened by an absolutely placed ::after or
# ::before (the invisible hit area that text links carry).
SMALL = """(floor) => {
  const sel = 'button,a[href],[role=button],[role=tab],input:not([type=hidden]),select,textarea,label[for],summary';
  const small = []; let seen = 0;
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    if (r.width < 2 || r.height < 2 || cs.visibility === 'hidden' || el.closest('[aria-hidden=true]')) continue;
    // A label is the control only when it stands in for a hidden field (the
    // Goodreads file picker); a caption above a visible field is not a target.
    if (el.tagName === 'LABEL' && el.control && el.control.getBoundingClientRect().width >= 2) continue;
    seen++;
    let w = r.width, h = r.height;
    for (const pseudo of ['::after', '::before']) {
      const p = getComputedStyle(el, pseudo);
      if (p.content === 'none' || p.position !== 'absolute') continue;
      const out = side => Math.max(0, -(parseFloat(p[side]) || 0));
      w = Math.max(w, r.width + out('left') + out('right'));
      h = Math.max(h, r.height + out('top') + out('bottom'));
    }
    if (w < floor - 0.5 || h < floor - 0.5)
      small.push({control: (el.getAttribute('aria-label') || el.textContent || el.id).trim().slice(0, 48),
                  w: Math.round(w), h: Math.round(h)});
  }
  return {seen, small};
}"""

# Every :hover rule the page holds, in its own sheet and in the rules the page
# runtime adds for style-hover, with whether it applies on this screen.
LIVE_HOVER = """() => {
  const live = [];
  const walk = (rules, media) => {
    for (const r of rules) {
      if (r.cssRules && r.media) { walk(r.cssRules, media.concat(r.media.mediaText)); continue; }
      if (r.selectorText && r.selectorText.includes(':hover')
          && media.every(m => matchMedia(m).matches)) live.push(r.selectorText);
    }
  };
  for (const s of document.styleSheets) { try { walk(s.cssRules, []); } catch (e) {} }
  return live;
}"""

# Lines a bottom-bar label takes: the distinct tops of its own text's boxes
# (the count beside My Shelf and Series is a separate span, left out).
BAR_LINES = """() => [...document.querySelectorAll('[data-m=bottomnav] button')].map(b => {
  const tops = new Set();
  for (const n of b.childNodes) {
    if (n.nodeType !== 3 || !n.textContent.trim()) continue;
    const r = document.createRange(); r.selectNodeContents(n);
    for (const box of r.getClientRects()) tops.add(Math.round(box.top));
  }
  const box = b.getBoundingClientRect();
  return {label: b.textContent.trim(), lines: tops.size, width: box.width,
          inside: box.left >= 0 && box.right <= innerWidth + 0.5};
})"""


def fixed_state(page):
    books = page.evaluate('() => window.SHELF_DATA.books.map(b => b.id)')
    assert len(books) >= 2, f'the served shelf needs two books: {books}'
    now = int(time.time() * 1000)
    return json.dumps({'v': 2, 'days': {}, 'stamps': {},
                       'states': {books[0]: {'s': 'want', 't': now}, books[1]: {'s': 'read', 't': now}},
                       'reading': {books[0]: {'s': True, 't': now}}})


def section(page, name, wide):
    bar = '[data-m="sidenav"]' if wide else '[data-m="bottomnav"]'
    page.locator(f'{bar} button').filter(has_text=name).first.tap()
    page.wait_for_timeout(300)


def check(page, where, results):
    page.wait_for_timeout(250)
    got = page.evaluate(SMALL, FLOOR)
    assert got['seen'] > 0, f'{where}: no controls found'
    assert not got['small'], f'{where}: controls under {FLOOR} px: {got["small"]}'
    results.append(f'{where}: {got["seen"]} controls, all at least {FLOOR} px')
    if evidence:
        page.screenshot(path=os.path.join(evidence, where.replace(' ', '-').replace('/', '-').lower() + '.png'))


with sync_playwright() as p:
    options = {'headless': True}
    if os.environ.get('CHROME_PATH'):
        options['executable_path'] = os.environ['CHROME_PATH']
    browser = p.chromium.launch(**options)
    try:
        for width, height in SIZES:
            ctx = browser.new_context(viewport={'width': width, 'height': height}, has_touch=True,
                                      is_mobile=True, reduced_motion='reduce')
            page = ctx.new_page()
            page.goto(url, wait_until='networkidle')
            state = fixed_state(page)
            page.route('**/api/state', lambda route: route.fulfill(body=state, content_type='application/json'))
            page.reload(wait_until='networkidle')
            tag = f'{width}x{height}'
            wide = width > 1032
            assert page.evaluate("() => matchMedia('(pointer: coarse)').matches && !matchMedia('(hover: hover)').matches"), \
                f'{tag}: the browser does not report a touch screen'
            results = []

            # The page is drawn edge to edge, so the safe-area insets reach the CSS.
            assert 'viewport-fit=cover' in page.evaluate("() => document.querySelector('meta[name=viewport]').content"), \
                f'{tag}: the viewport does not cover the screen, so the safe-area insets read 0'

            live = page.evaluate(LIVE_HOVER)
            assert not live, f'{tag}: hover looks apply on a touch screen: {live}'
            results.append('no hover look applies')

            check(page, f'{tag} home', results)
            section(page, 'My Shelf', wide)
            page.get_by_role('button', name='add a book').first.tap()
            check(page, f'{tag} my shelf', results)
            section(page, 'Series', wide)
            page.get_by_role('button', name='the full run').first.tap()
            check(page, f'{tag} series', results)
            section(page, 'Finished Brews', wide)
            check(page, f'{tag} finished brews', results)
            page.locator('.arc-cover[data-arc-book]').first.tap()
            page.wait_for_selector('.arc-sheet')
            check(page, f'{tag} book card', results)
            page.locator('.arc-close').tap()
            section(page, 'Settings', wide)
            for tab in SETTINGS_TABS:
                page.locator('[data-m="setTabs"] [role=tab]').filter(has_text=tab).tap()
                check(page, f'{tag} settings {tab}', results)

            # A tap moved focus to the Settings heading; a browser that calls
            # that focus visible must still draw no box around a heading.
            page.evaluate("() => document.getElementById('set-h').focus({focusVisible: true})")
            page.wait_for_timeout(100)
            ring = page.evaluate("""() => { const h = document.getElementById('set-h'), cs = getComputedStyle(h);
              return {visible: h.matches(':focus-visible'), outline: cs.outlineStyle, shadow: cs.boxShadow}; }""")
            assert ring['outline'] == 'none' and ring['shadow'] == 'none', f'{tag}: the heading draws a focus box: {ring}'
            results.append('the focused Settings heading draws no box')

            if wide:
                bottom = page.evaluate("() => [document.querySelector('[data-m=sidepanel]').getBoundingClientRect().bottom, innerHeight]")
                assert bottom[0] <= bottom[1], f'{tag}: the side panel runs past the window: {bottom}'
                results.append(f'side panel ends at {bottom[0]:.0f} of {bottom[1]} px')
            for line in results:
                print('PASS', line, flush=True)
            ctx.close()

        # The bottom bar: one line per label from the narrowest iPhone up.
        for width in (375, 390, 820):
            ctx = browser.new_context(viewport={'width': width, 'height': 812}, has_touch=True, is_mobile=True)
            page = ctx.new_page()
            page.goto(url, wait_until='networkidle')
            labels = page.evaluate(BAR_LINES)
            assert len(labels) == 5, labels
            for b in labels:
                assert b['lines'] == 1, f'{width} px: "{b["label"]}" wraps to {b["lines"]} lines: {labels}'
                assert b['width'] >= FLOOR, f'{width} px: "{b["label"]}" is narrower than {FLOOR} px: {labels}'
                assert b['inside'], f'{width} px: "{b["label"]}" runs off the screen: {labels}'
            print(f'PASS {width} px: every bottom bar label on one line', flush=True)
            if evidence:
                page.screenshot(path=os.path.join(evidence, f'bottom-bar-{width}.png'),
                                clip={'x': 0, 'y': 812 - 64, 'width': width, 'height': 64})
            ctx.close()
        print('OK')
    finally:
        browser.close()
