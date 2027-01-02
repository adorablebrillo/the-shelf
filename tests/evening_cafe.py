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
two reading days) and the first visit's calls in memory with made-up books,
so nothing is saved to the server. In Chromium it keeps the frames the
screencast sends during a reload (samples of the painted frames, from the
new page's first paint on), so a flash of the other look shows up; the look
when the body first appears is checked separately, before any paint. Every
request the page sends, to any address, is recorded: none may carry the
look, and a pick or a device scheme change sends no write (the page's own
background reads are GETs and may run). The open page
keeps its own choice when another tab saves one.

The saved-choice rule is a bounded check: for every stored value (none,
daylight, evening, follow my device and one the page does not know) under
both device colour schemes, the reload paints the expected look from its
first sampled frame and lights the matching button; and each choice picked with the
switch reads back after a reload. A device that will not save the choice
still gets the look and is told it lasts until a reload.

The contrast sweep walks Home with and without a season goal (the goal
question sits below the issue line on a phone and beside the season on an
iPad), My Shelf with the add-a-book form open, Series with a full run open,
Finished Brews, a book card, the four Settings tabs and the whole first
visit: doorway, counter with its Goodreads and by-hand panels, the five
steps of the order, the tasting flight, its results and the first issue.
Hint text in empty fields counts, and the browser bar must match the
masthead green of the season. The clock is set inside each season.
journey() is that walk; the evidence captures import it too.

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

url = None
evidence = None
# the served season goal is left unset while this is True (Home asks for one)
GOAL = {'unset': False}
# every request the page sends: (method, url, body)
SENT = []
ENGINE = os.environ.get('SHELF_BROWSER', 'chromium')
FLOOR = 44
T = 1763640000000
SEASONS = [('christmas', '2026-11-20'), ('autumn', '2026-10-05'), ('winter', '2027-01-20'),
           ('spring', '2027-04-10'), ('summer', '2027-07-10')]

# made-up tasting-flight books, in the shape GET /api/flight answers
FLIGHT = {'books': [
    {'id': 'emberandoak--wrenhollis', 'title': 'Ember and Oak', 'author': 'Wren Hollis', 'cover': '',
     'date': '2025-03-01', 'genre': 'Romance', 'appleId': '1', 'url': '', 'rating': 4.6, 'rating_count': 900,
     'interest': 'romantasy', 'label': 'Romantasy'},
    {'id': 'overtime--jessriley', 'title': 'Overtime', 'author': 'Jess Riley', 'cover': '',
     'date': '2025-01-01', 'genre': 'Romance', 'appleId': '3', 'url': '', 'rating': 4.2, 'rating_count': 300,
     'interest': 'sport', 'label': 'Sport romance'}], 'short': []}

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
  // hint text in an empty field, drawn in the field's own placeholder colour
  for (const el of document.querySelectorAll('input[placeholder],textarea[placeholder]')) {
    const r = el.getBoundingClientRect();
    if (el.value || r.width < 2 || r.height < 2 || getComputedStyle(el).visibility === 'hidden') continue;
    seen++;
    const fg = parse(getComputedStyle(el, '::placeholder').color);
    for (const b of grounds(el)) {
      const q = ratio(over(fg, b), b);
      if (q < 4.5) { low.push({text: 'hint: ' + el.placeholder.slice(0, 34), ratio: Math.round(q * 100) / 100, color: getComputedStyle(el, '::placeholder').color}); break; }
    }
  }
  return {seen, low};
}"""

# The painted frames of a reload, each as its mean brightness (0 black, 1 white).
BRIGHTNESS = """async (data) => { const im = new Image(); im.src = 'data:image/png;base64,' + data; await im.decode();
  const c = document.createElement('canvas'); c.width = 39; c.height = 84; const x = c.getContext('2d');
  x.drawImage(im, 0, 0, 39, 84); const d = x.getImageData(0, 0, 39, 84).data; let t = 0;
  for (let i = 0; i < d.length; i += 4) t += (.2126 * d[i] + .7152 * d[i + 1] + .0722 * d[i + 2]) / 255;
  return t / (d.length / 4); }"""


def state(page):
    books = page.evaluate('() => window.SHELF_DATA.books.map(b => b.id)')
    assert len(books) >= 3, f'the served shelf needs three books: {books}'
    return json.dumps({'v': 2, 'stamps': {}, 'days': {books[0]: ['2026-11-17', '2026-11-18'], books[1]: ['2026-11-12']},
                       'states': {books[0]: {'s': 'want', 't': T}, books[1]: {'s': 'read', 't': T}, books[2]: {'s': 'loved', 't': T}},
                       'reading': {books[0]: {'s': True, 't': T}}})


def open_page(browser, scheme='light', date=None, size=(390, 844), look_choice=None):
    """A touch screen on the served shelf. Nothing the page writes reaches the
    server: /api/state and the first visit's calls are answered in memory."""
    ctx = browser.new_context(viewport={'width': size[0], 'height': size[1]}, has_touch=True, is_mobile=True,
                              reduced_motion='reduce', color_scheme=scheme)
    ctx.add_init_script(FIRST_PAINT)
    # from the first request of the first load on
    ctx.on('request', lambda r: SENT.append((r.method, r.url, r.post_data or '')))
    if look_choice:
        ctx.add_init_script(f"try{{localStorage.setItem('shelf.look',{json.dumps(look_choice)})}}catch(e){{}}")
    page = ctx.new_page()
    if date:
        page.clock.set_fixed_time(date + 'T12:00:00')
    page.goto(url, wait_until='networkidle')
    st = state(page)
    GOAL['unset'] = False

    def interests(route):
        if route.request.method == 'POST':
            return route.fulfill(json={'ok': True, 'need_survey': False, 'catalog': [], 'split': []})
        j = route.fetch().json()
        if GOAL['unset']:
            j['season_goal'], j['need_survey'] = None, False
        route.fulfill(json=j)
    page.route('**/api/state', lambda r: r.fulfill(body=st, content_type='application/json'))
    page.route('**/api/interests', interests)
    page.route('**/api/flight', lambda r: r.fulfill(json=FLIGHT))
    page.route('**/api/flight/pour', lambda r: r.fulfill(json={'ok': True, 'suggest': [
        {'id': 'romantasy', 'label': 'Romantasy', 'dial': 'into it', 'to': 'obsessed', 'way': 'up', 'score': 4}]}))
    page.route('**/api/books', lambda r: r.fulfill(json={'ok': True, 'book': True}) if r.request.method != 'GET' else r.fallback())
    page.route('**/api/status', lambda r: r.fulfill(json={'key_set': False, 'model': None}))
    page.route('**/api/settings', lambda r: r.fulfill(json={'ok': True}) if r.request.method == 'POST' else r.fallback())
    page.reload(wait_until='networkidle')
    return ctx, page


def writes(sent):
    """The requests that could save something: every one but a plain read
    (Settings and Home poll the server with GETs on their own)."""
    return [(m, u, b[:120]) for m, u, b in sent if m not in ('GET', 'HEAD')]


def carries_look(sent):
    """The requests, to any address, that carry the look or the choice."""
    words = ('look', 'evening', 'daylight', '"device"', 'follow my device')
    return [(m, u, b[:120]) for m, u, b in sent
            if 'look' in u.lower() or any(w in b.lower() for w in words)]


def reload_frames(page):
    """Reload and return the brightness of the frames Chromium's screencast
    sends from the new page's first paint on. They are samples of what was
    painted, not a record of every frame; the look when the body first
    appears (FIRST_PAINT) is the separate pre-paint signal."""
    if ENGINE != 'chromium':
        page.reload(wait_until='networkidle')
        return None
    cdp = page.context.new_cdp_session(page)
    frames = []

    def got(e):
        frames.append((e['metadata'].get('timestamp', 0) * 1000, e['data']))
        cdp.send('Page.screencastFrameAck', {'sessionId': e['sessionId']})
    cdp.on('Page.screencastFrame', got)
    cdp.send('Page.startScreencast', {'format': 'png', 'everyNthFrame': 1})
    page.reload(wait_until='networkidle')
    page.wait_for_timeout(300)
    cdp.send('Page.stopScreencast')
    cdp.detach()
    # the old page stays on screen until the new one paints: keep only the
    # frames from the new page's first paint on
    first = page.evaluate("() => { const p = performance.getEntriesByName('first-paint')[0];"
                          " return p ? performance.timeOrigin + p.startTime : 0; }")
    kept = [d for t, d in frames if t >= first - 5]
    assert first and kept, f'no frame of the new page was painted ({len(frames)} frames, first paint {first})'
    return [round(page.evaluate(BRIGHTNESS, d), 3) for d in kept]


def expect_frames(frames, want, where):
    """Every sampled frame is dark in Evening and light in Daylight: no flash of the other look."""
    if frames is None:
        return ''
    bad = [b for b in frames if (b > .3 if want == 'evening' else b < .5)]
    assert not bad, f'{where}: a frame of the other look was painted ({frames})'
    return f', {len(frames)} sampled frames all {"dark" if want == "evening" else "light"}'


def look(page):
    return page.evaluate("() => document.documentElement.getAttribute('data-look')")


def saved(page):
    return page.evaluate("() => localStorage.getItem('shelf.look')")


def dark(rgb):
    r, g, b = [int(x) for x in rgb[rgb.index('(') + 1:rgb.index(')')].split(',')[:3]]
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255 < 0.2


def section(page, name):
    bar = '[data-m="sidenav"]' if page.viewport_size['width'] > 1032 else '[data-m="bottomnav"]'
    page.locator(f'{bar} button').filter(has_text=name).first.tap()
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


def journey(page, at):
    """Walk every view and call at(name) in each: the one journey the test's
    contrast sweep and the evidence captures share."""
    at('home')
    # no season goal yet: the goal question sits below the issue line on a
    # phone and beside the season on an iPad
    GOAL['unset'] = True
    page.reload(wait_until='networkidle')
    page.locator('[data-m="goalset"]:visible').first.wait_for()
    at('home-no-goal')
    GOAL['unset'] = False
    page.reload(wait_until='networkidle')
    section(page, 'My Shelf')
    page.get_by_role('button', name='add a book').first.tap()
    at('my-shelf')
    section(page, 'Series')
    page.get_by_role('button', name='the full run').first.tap()
    at('series')
    section(page, 'Finished Brews')
    at('finished-brews')
    page.locator('.arc-cover[data-arc-book]').first.tap()
    page.wait_for_selector('.arc-sheet')
    at('book-card')
    page.locator('.arc-close').tap()
    section(page, 'Settings')
    for tab in ['Shelf', 'The book brew', 'Authors', 'Import']:
        page.locator('[data-m="setTabs"] [role=tab]').filter(has_text=tab).tap()
        at('settings-' + tab.lower().replace(' ', '-'))
    page.evaluate('() => window.SHELF_VISIT.again()')
    page.wait_for_selector('#shelf-visit')
    at('visit-doorway')
    page.get_by_role('button', name='Step inside').tap()
    page.get_by_text('What are you bringing in today?').wait_for()
    at('visit-counter')
    page.locator('#shelf-visit button').filter(has_text='Bring my Goodreads shelf').first.tap()
    page.get_by_text('Get your export file from Goodreads:').wait_for()
    at('visit-counter-import')
    page.locator('#shelf-visit button').filter(has_text='Add books by hand').first.tap()
    page.get_by_role('button', name='Next: your order').wait_for()
    at('visit-counter-by-hand')
    page.locator('#shelf-visit button').filter(has_text='Start with nothing').first.tap()
    page.wait_for_selector('#shelf-survey.visit')
    at('visit-order-1')
    for n in range(2, 6):
        page.locator('#shelf-survey').get_by_role('button', name='next').tap()
        at(f'visit-order-{n}')
    page.locator('#shelf-survey').get_by_role('button', name='save my order').tap()
    page.wait_for_selector('#shelf-visit .bk')
    at('visit-tasting-flight')
    page.get_by_role('button', name='loved Ember and Oak').tap()
    page.wait_for_timeout(300)
    page.get_by_role('button', name='Pour my results').tap()
    page.get_by_role('button', name='Turn Romantasy up to obsessed').wait_for()
    at('visit-tasting-results')
    page.get_by_role('button', name='Next: your first issue').tap()
    page.locator('#fv-key').wait_for()
    at('visit-first-issue')


def main():
    global url, evidence
    url = sys.argv[1].rstrip('/')
    evidence = sys.argv[2] if len(sys.argv) > 2 else None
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
            note = expect_frames(reload_frames(page), 'evening', 'Evening reload')
            first = page.evaluate('() => window.__firstLook')
            assert first and first['look'] == 'evening' and dark(first['bg']), f'the first paint was not Evening: {first}'
            print(f'PASS after a reload the body first appears in Evening ({first["bg"]}){note}')

            # 4. Follow my device follows the dark-mode setting, live and on reload.
            section(page, 'Settings')
            tap_choice(page, 'Follow my device')
            assert saved(page) == 'device' and pressed(page) == ['follow my device'], (saved(page), switch(page))
            assert look(page) == 'day', look(page)
            page.emulate_media(color_scheme='dark')
            page.wait_for_timeout(200)
            assert look(page) == 'evening', 'Follow my device did not follow the device to dark'
            note = expect_frames(reload_frames(page), 'evening', 'Follow my device, dark')
            first = page.evaluate('() => window.__firstLook')
            assert first['look'] == 'evening' and dark(first['bg']), first
            page.emulate_media(color_scheme='light')
            page.wait_for_timeout(200)
            assert look(page) == 'day', 'Follow my device did not follow the device back to light'
            note2 = expect_frames(reload_frames(page), 'day', 'Follow my device, light')
            first = page.evaluate('() => window.__firstLook')
            assert first['look'] == 'day' and (first['bg'] == 'rgba(0, 0, 0, 0)' or not dark(first['bg'])), first
            print(f'PASS Follow my device follows dark mode at once and from the first paint (dark{note}; light{note2})')

            # 5. Daylight goes back to the look of today.
            section(page, 'Settings')
            tap_choice(page, 'Daylight')
            assert look(page) == 'day' and saved(page) == 'day' and body_bg(page) == day_bg, (look(page), saved(page), body_bg(page))
            note = expect_frames(reload_frames(page), 'day', 'Daylight reload')
            first = page.evaluate('() => window.__firstLook')
            # Daylight's first paint is as it always was: the page's own style
            # arrives with the page, so the body is clear or parchment, never dark
            assert first['look'] == 'day' and (first['bg'] in ('rgba(0, 0, 0, 0)', day_bg)), first
            print(f'PASS Daylight is kept and the first paint is not dark ({first["bg"]}){note}')
            ctx.close()

            # 6. The saved-choice rule, every case: each stored value under each
            # device scheme reloads into the expected look and lit button, and each
            # choice picked with the switch reads back after a reload.
            CHOICES = {None: 'daylight', 'day': 'daylight', 'evening': 'evening', 'device': 'follow my device',
                       'sepia': 'daylight'}
            cases = 0
            for scheme in ('light', 'dark'):
                ctx, page = open_page(browser, scheme=scheme)
                section(page, 'Settings')
                for stored, button in CHOICES.items():
                    page.evaluate('(v) => v === null ? localStorage.removeItem("shelf.look") : localStorage.setItem("shelf.look", v)', stored)
                    want = 'evening' if stored == 'evening' or (stored == 'device' and scheme == 'dark') else 'day'
                    where = f'stored {stored!r}, device {scheme}'
                    expect_frames(reload_frames(page), want, where)
                    first = page.evaluate('() => window.__firstLook')
                    assert first['look'] == want and look(page) == want, f'{where}: {first}, now {look(page)}, want {want}'
                    section(page, 'Settings')
                    assert pressed(page) == [button], f'{where}: lit {pressed(page)}, want {button}'
                    cases += 1
                for label, value in (('Evening', 'evening'), ('Follow my device', 'device'), ('Daylight', 'day')):
                    before = len(SENT)
                    tap_choice(page, label)
                    page.wait_for_timeout(300)
                    sent = writes(SENT[before:]) + carries_look(SENT[before:])
                    assert not sent, f'picking {label} sent requests: {sent}'
                    want = 'evening' if value == 'evening' or (value == 'device' and scheme == 'dark') else 'day'
                    where = f'picked {label}, device {scheme}'
                    expect_frames(reload_frames(page), want, where)
                    assert saved(page) == value and look(page) == want, f'{where}: saved {saved(page)}, look {look(page)}'
                    section(page, 'Settings')
                    assert pressed(page) == [label.lower()], f'{where}: lit {pressed(page)}'
                    cases += 1
                ctx.close()
            print(f'PASS the saved choice reads back in all {cases} cases (5 stored values and 3 picks, under light and dark)')

            # 6b. The open page keeps its own choice: another tab saving a look
            # does not move it when the device scheme changes, and the lit
            # button always matches the page. Changing the scheme sends nothing.
            ctx, page = open_page(browser)
            section(page, 'Settings')
            tap_choice(page, 'Follow my device')
            page.evaluate("() => localStorage.setItem('shelf.look', 'evening')")   # another tab picks Evening
            before = len(SENT)
            for scheme, want in (('dark', 'evening'), ('light', 'day'), ('dark', 'evening'), ('light', 'day')):
                page.emulate_media(color_scheme=scheme)
                page.wait_for_timeout(200)
                assert look(page) == want and pressed(page) == ['follow my device'], \
                    f'device {scheme}: look {look(page)}, lit {pressed(page)}'
            sent = writes(SENT[before:]) + carries_look(SENT[before:])
            assert not sent, f'a scheme change sent requests: {sent}'
            ctx.close()
            leaks = carries_look(SENT)
            assert not leaks, f'a request carried the look: {leaks[:4]}'
            print(f'PASS the open page keeps its choice when another tab saves one; picks and scheme changes send no write, '
                  f'and none of the {len(SENT)} requests sent so far, to any address, carries the look')

            # 7. A device that will not save: the look still changes, the lit
            # button matches it, and the note says it lasts until a reload.
            ctx, page = open_page(browser)
            page.evaluate("""() => { const set = Storage.prototype.setItem;
              Storage.prototype.setItem = function (k, v) { if (k === 'shelf.look') throw new DOMException('full', 'QuotaExceededError'); return set.call(this, k, v); }; }""")
            section(page, 'Settings')
            assert page.locator('[data-m="looklost"]').count() == 0
            tap_choice(page, 'Evening')
            assert look(page) == 'evening' and pressed(page) == ['evening'] and saved(page) is None, (look(page), pressed(page), saved(page))
            lost = page.locator('[data-m="looklost"]')
            assert lost.count() == 1 and 'until you reload' in lost.inner_text(), 'no note that the choice was not saved'
            tap_choice(page, 'Daylight')
            assert look(page) == 'day' and pressed(page) == ['daylight'], (look(page), pressed(page))
            print('PASS a device that will not save still changes the look, lights the same button and says it lasts until a reload')
            ctx.close()

            # 8. Each season's evening palette: its own page colour, and 4.5:1 for every line of text.
            tints = {}
            for key, date in SEASONS:
                ctx, page = open_page(browser, date=date)
                page.evaluate("() => localStorage.setItem('shelf.look','evening')")
                page.reload(wait_until='networkidle')
                assert page.evaluate("() => document.documentElement.getAttribute('data-season')") == key
                tints[key] = body_bg(page)
                assert dark(tints[key]), (key, tints[key])
                bar = page.evaluate("() => [document.querySelector('meta[name=theme-color]').content,"
                                    " getComputedStyle(document.documentElement).getPropertyValue('--forest-bg').trim()]")
                assert bar[0].lower() == bar[1].lower(), f'{key}: the browser bar {bar[0]} is not the masthead green {bar[1]}'
                views = []

                def sweep(name):
                    page.wait_for_timeout(300)
                    got = page.evaluate(CONTRAST)
                    assert got['seen'] > 0, f'{key} {name}: no text found'
                    assert not got['low'], f'{key} {name}: text under 4.5:1: {got["low"][:6]}'
                    views.append(f'{name} ({got["seen"]})')
                    shot(page, f'{key}-{name}')
                    if name == 'home-no-goal':   # the iPad's place for the goal question too
                        page.set_viewport_size({'width': 1180, 'height': 820})
                        sweep('home-no-goal-1180')
                        page.set_viewport_size({'width': 390, 'height': 844})
                journey(page, sweep)
                print(f'PASS {key} evening on {tints[key]}: every text at 4.5:1 or more in ' + ', '.join(views), flush=True)
                ctx.close()
            assert len(set(tints.values())) == len(SEASONS), f'two seasons share an evening page colour: {tints}'
            print('PASS each of the five seasons has its own evening page colour')
            print('OK')
        finally:
            browser.close()


if __name__ == '__main__':
    main()
