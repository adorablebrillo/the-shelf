#!/usr/bin/env python3
"""The first visit (THS-72's accepted plan), driven in a browser.

The intents it owns:
  · a new install (the server answers first_visit) opens the first visit at
    the doorway, and a shelf that owes only the survey opens the survey alone;
  · "Skip the visit" leaves the doorway and still opens the owed survey;
  · the walk ends at the counter, "Start with nothing" goes to her order, and
    the order is saved without starting a run (the first issue starts it);
  · a flight mark is an ordinary verdict on her shelf: the first mark adds the
    book (POST /api/books) and posts the verdict (POST /api/state); a mark
    taken back while its book is still being added takes the book off again;
  · "Pour my results" sends her marks with the interest each book was poured
    for, and only "Turn it up" posts a dial, naming the dial it turns from;
    "Pour again" shows the fresh suggestions;
  · "Brew my first issue" saves the key, then starts the run;
  · Settings' "Visit the doorway again" opens the visit with "Leave the
    visit" in place of the skip.

Run: python3 tests/first_visit.py http://127.0.0.1:8811
Serve a made-up shelf (see verify-the-shelf). The test saves nothing on the
server: it reads the served GET /api/interests and marks it as a new
install, and answers the calls the visit writes in memory, recording what
the page sent. Requires Python Playwright and Chromium; set CHROME_PATH when
Playwright's own Chromium is not installed.
"""
import json
import os
import sys
from playwright.sync_api import sync_playwright

url = sys.argv[1]

# made-up flight books, in the shape GET /api/flight answers (no cover: the
# page draws a house edition)
FLIGHT = {'books': [
    {'id': 'emberandoak--wrenhollis', 'title': 'Ember and Oak', 'author': 'Wren Hollis', 'cover': '',
     'date': '2025-03-01', 'genre': 'Romance', 'appleId': '1', 'url': '', 'rating': 4.6, 'rating_count': 900,
     'interest': 'romantasy', 'label': 'Romantasy'},
    {'id': 'thesaltcrown--maraveil', 'title': 'The Salt Crown', 'author': 'Mara Veil', 'cover': '',
     'date': '2024-09-01', 'genre': 'Romance', 'appleId': '2', 'url': '', 'rating': 4.4, 'rating_count': 400,
     'interest': 'romantasy', 'label': 'Romantasy'},
    {'id': 'overtime--jessriley', 'title': 'Overtime', 'author': 'Jess Riley', 'cover': '',
     'date': '2025-01-01', 'genre': 'Romance', 'appleId': '3', 'url': '', 'rating': 4.2, 'rating_count': 300,
     'interest': 'sport', 'label': 'Sport romance'}], 'short': []}


def run(p, case):
    options = {'headless': True}
    if os.environ.get('CHROME_PATH'):
        options['executable_path'] = os.environ['CHROME_PATH']
    browser = p.chromium.launch(**options)
    page = browser.new_page(viewport={'width': 390, 'height': 844}, reduced_motion='reduce', has_touch=True)
    # adding a book asks Apple Books for its page first, which can take seconds:
    # the page's add-book call is held back the same way
    page.add_init_script('''(() => { const f = window.fetch;
      window.fetch = (u, o) => (String(u).endsWith('/api/books') && o && o.method === 'POST')
        ? new Promise(r => setTimeout(r, 700)).then(() => f(u, o)) : f(u, o); })()''')
    sent = []
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))

    def record(route, answer):
        r = route.request
        sent.append((r.method, r.url.split('/api/')[1].split('?')[0], json.loads(r.post_data or 'null')))
        route.fulfill(json=answer)

    saved = {'done': False}

    def interests(route):
        if route.request.method == 'POST':
            body = json.loads(route.request.post_data)
            saved['done'] = True
            sent.append(('POST', 'interests', body))
            return route.fulfill(json={'ok': True, **body, 'need_survey': False, 'catalog': [], 'split': []})
        j = route.fetch().json()   # the served shelf's real answer
        j['need_survey'] = not saved['done']
        j['surveyed'] = None
        j['first_visit'] = case['first_visit'] and not saved['done']
        route.fulfill(json=j)

    page.route('**/api/interests', interests)
    page.route('**/api/flight', lambda r: record(r, FLIGHT))
    page.route('**/api/flight/pour', lambda r: record(r, {'ok': True, 'suggest': [
        {'id': 'romantasy', 'label': 'Romantasy', 'dial': 'into it', 'to': 'obsessed', 'way': 'up', 'score': 4}]}))
    page.route('**/api/interests/dial', lambda r: record(r, {'ok': True, 'interests': [], 'need_survey': False}))
    page.route('**/api/status', lambda r: r.fulfill(json={'key_set': False, 'model': None}))
    page.route('**/api/settings', lambda r: record(r, {'ok': True}) if r.request.method == 'POST' else r.fallback())
    page.route('**/api/run', lambda r: record(r, {'ok': True, 'started': True, 'mode': 'adhoc'}))
    page.route('**/api/books', lambda r: record(r, {'ok': True, 'book': True}) if r.request.method != 'GET' else r.fallback())
    page.route('**/api/state', lambda r: record(r, {'ok': True}) if r.request.method == 'POST' else r.fallback())
    page.goto(url, wait_until='networkidle')
    page.wait_for_timeout(500)
    return browser, page, sent, errors


def is_open(page, el):
    return page.evaluate("(id) => !!document.getElementById(id)", el)


def posts(sent, path):
    return [b for m, p, b in sent if p == path and m != 'GET']


with sync_playwright() as p:
    # 1. a shelf that owes only the survey: no visit, the survey opens
    browser, page, sent, errors = run(p, {'first_visit': False})
    assert not is_open(page, 'shelf-visit') and is_open(page, 'shelf-survey'), 'a shelf with books did not get the survey alone'
    print('PASS a shelf with books: the survey alone opens', flush=True)
    browser.close()

    # 2. skip at the doorway: the owed survey still opens
    browser, page, sent, errors = run(p, {'first_visit': True})
    assert is_open(page, 'shelf-visit') and not is_open(page, 'shelf-survey'), 'a new install did not open the first visit'
    page.get_by_role('button', name='Step inside').wait_for()
    print('PASS a new install: the first visit opens at the doorway', flush=True)
    page.get_by_role('button', name='Skip the visit').click()
    page.wait_for_selector('#shelf-survey')
    assert not is_open(page, 'shelf-visit'), 'Skip left the visit open'
    print('PASS Skip the visit: the owed survey opens', flush=True)
    browser.close()

    # 3. the whole visit
    browser, page, sent, errors = run(p, {'first_visit': True})
    page.get_by_role('button', name='Step inside').click()
    # reduced motion: the walk cuts straight to the counter
    page.get_by_text('What are you bringing in today?').wait_for(timeout=1500)
    print('PASS reduced motion: Step inside cuts to the counter', flush=True)
    page.get_by_role('button', name='Start with nothing').click()
    page.wait_for_selector('#shelf-survey.visit')
    for _ in range(4):
        page.locator('#shelf-survey').get_by_role('button', name='next').click()
    page.locator('#shelf-survey').get_by_role('button', name='save my order').click()
    page.wait_for_selector('#shelf-visit .bk')
    order = posts(sent, 'interests')
    assert len(order) == 1 and order[0]['start_run'] is False, ('the order started a run', order)
    print('PASS the order saves without starting a run', flush=True)

    page.get_by_role('button', name='loved Ember and Oak').click()
    page.wait_for_timeout(400)
    page.get_by_role('button', name='want to read The Salt Crown').click()
    page.wait_for_timeout(400)
    page.get_by_role('button', name='not sure — Overtime').click()
    page.wait_for_timeout(400)
    added = [b['id'] for b in posts(sent, 'books')]
    states = [b['states'] for b in posts(sent, 'state') if 'states' in b]   # Home also posts kept stamps
    assert added == ['emberandoak--wrenhollis', 'thesaltcrown--maraveil'], added
    assert [list(s.items())[0][0] for s in states] == added, states
    assert [list(s.values())[0]['s'] for s in states] == ['loved', 'want'], states
    print('PASS flight marks: the book is added, then the verdict posted; not sure posts nothing', flush=True)

    # she taps want on a book and takes it back at once, before its add returns
    page.get_by_role('button', name='want to read Overtime').click()
    page.get_by_role('button', name='want to read Overtime').click()
    page.wait_for_timeout(1500)
    ot = [(m, b) for m, p, b in sent if p == 'books' and b and b.get('id') == 'overtime--jessriley']
    assert [m for m, b in ot] == ['POST', 'DELETE'], ('the book stayed on her shelf', ot)
    print('PASS a mark taken back during its add takes the book off again', flush=True)

    page.get_by_role('button', name='Pour my results').click()
    page.get_by_role('button', name='Turn Romantasy up to obsessed').wait_for()
    assert posts(sent, 'flight/pour') == [{'marks': [{'interest': 'romantasy', 's': 'loved'},
                                                    {'interest': 'romantasy', 's': 'want'}]}], posts(sent, 'flight/pour')
    assert posts(sent, 'interests/dial') == [], 'a dial was posted before she accepted'
    page.get_by_role('button', name='Turn Romantasy up to obsessed').click()
    page.get_by_text('Romantasy is now obsessed.').wait_for()
    assert posts(sent, 'interests/dial') == [{'id': 'romantasy', 'dial': 'obsessed', 'from': 'into it'}], posts(sent, 'interests/dial')
    print('PASS pour sends her marks; only Turn it up posts the dial', flush=True)
    # pouring again works the suggestions out afresh: no row still says it was turned
    page.get_by_role('button', name='Pour again').click()
    page.get_by_role('button', name='Turn Romantasy up to obsessed').wait_for()
    assert page.get_by_text('Romantasy is now obsessed.').count() == 0, 'Pour again kept the old turned row'
    print('PASS Pour again shows the fresh suggestions', flush=True)

    page.get_by_role('button', name='Next: your first issue').click()
    page.locator('#fv-key').fill('sk-or-made-up-test-key')
    page.get_by_role('button', name='Brew my first issue').click()
    page.get_by_text('Your first issue is brewing.').wait_for()
    order = [p for m, p, b in sent if p in ('settings', 'run')]
    assert order == ['settings', 'run'], order
    assert posts(sent, 'settings') == [{'api_key': 'sk-or-made-up-test-key'}]
    print('PASS Brew my first issue saves the key, then starts the run', flush=True)
    page.get_by_role('button', name='Go to Home').click()
    page.wait_for_timeout(300)
    assert not is_open(page, 'shelf-visit'), 'Go to Home left the visit open'

    # 4. Settings opens the visit again, to leave at any stop
    page.get_by_role('button', name='Settings').first.click()
    page.locator('#tab-bookameter').click()
    page.get_by_role('button', name='Visit the doorway again').click()
    page.get_by_role('button', name='Leave the visit').wait_for()
    assert page.get_by_role('button', name='Skip the visit').count() == 0
    page.get_by_role('button', name='Leave the visit').click()
    assert not is_open(page, 'shelf-visit')
    print('PASS Visit the doorway again opens the visit with Leave the visit', flush=True)
    assert not errors, errors
    browser.close()
