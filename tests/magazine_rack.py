#!/usr/bin/env python3
"""Exercise the issue cover and rack against a served, made-up shelf."""
import json
import os
import sys
import urllib.request
from playwright.sync_api import sync_playwright

url = sys.argv[1].rstrip('/')
state_path = sys.argv[2]
evidence = sys.argv[3]
chrome = os.environ.get('CHROME_PATH', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')


def state():
    with urllib.request.urlopen(url + '/api/state') as response:
        return json.load(response)


def reset():
    with open(state_path, 'w') as f:
        json.dump({'states': {'wildfireseason--adaquill': {'s': 'loved', 't': 1},
                              'bluelinebillionaire--sawyerkent': {'s': 'skip', 't': 1}},
                   'days': {'wildfireseason--adaquill': ['2024-01-01']},
                   'reading': {'bluelinebillionaire--sawyerkent': {'s': False, 't': 1}},
                   'stamps': {'issue:1': {'s': True, 't': 1}}}, f)


def fit(page):
    return page.evaluate('''() => ({width:document.documentElement.scrollWidth, viewport:innerWidth,
      small:[...document.querySelectorAll('button')].filter(e => {const r=e.getBoundingClientRect();
      return r.width>0 && r.height>0 && (r.width<43.5 || r.height<43.5)}).map(e=>e.textContent.trim())})''')


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True, executable_path=chrome)
    for width, height in [(390, 844), (820, 1180), (1180, 820)]:
        reset()
        context = browser.new_context(viewport={'width': width, 'height': height}, has_touch=True, is_mobile=True)
        page = context.new_page()
        page.goto(url, wait_until='domcontentloaded')
        cover = page.get_by_role('region', name='Issue cover')
        cover.wait_for()
        assert 'November 2024' in cover.inner_text()
        assert 'The Penalty Box' in cover.inner_text()
        assert 'in this issue' in cover.inner_text().lower()
        page.screenshot(path=os.path.join(evidence, 'cover-%s.png' % width))
        geometry = fit(page)
        assert geometry['width'] <= geometry['viewport'], geometry
        assert not geometry['small'], geometry
        cover.get_by_role('button', name='Open the issue').click()
        page.get_by_role('region', name='My reading corner').wait_for()
        page.reload(wait_until='domcontentloaded')
        page.get_by_role('region', name='My reading corner').wait_for()
        page.get_by_role('button', name='The Magazine Rack').click()
        rack = page.get_by_role('region', name='The Magazine Rack')
        rack.wait_for()
        text = rack.inner_text()
        assert 'October 2024' in text and 'November 2024' in text, text
        assert 'You kept 1 of 2 picks' in text, text
        assert '1 loved' in text and '1 not for me' in text, text
        page.screenshot(path=os.path.join(evidence, 'rack-%s.png' % width))
        geometry = fit(page)
        assert geometry['width'] <= geometry['viewport'] and not geometry['small'], geometry
        rack.get_by_role('button', name="See today's cover again").click()
        page.get_by_role('region', name='Issue cover').get_by_role('button', name='See the Magazine Rack').click()
        rack.get_by_role('button', name='No. 1 · October 2024').click()
        past = page.get_by_role('region', name='Past issue')
        past.wait_for()
        assert 'Wildfire Season' in past.inner_text() and 'loved' in past.inner_text()
        assert 'Blueline Billionaire' in past.inner_text() and 'not for me' in past.inner_text()
        assert past.get_by_role('button').count() == 1
        saved = state()
        assert '2024-11' in saved.get('seen_covers', [])
        assert saved['days']['wildfireseason--adaquill'] == ['2024-01-01']
        assert saved['stamps']['issue:1']['s'] is True
        assert saved['reading']['bluelinebillionaire--sawyerkent']['s'] is False
        context.close()
        second = browser.new_context(viewport={'width': width, 'height': height}, has_touch=True, is_mobile=True)
        other = second.new_page()
        other.goto(url, wait_until='domcontentloaded')
        other.get_by_role('region', name='My reading corner').wait_for()
        assert other.get_by_role('region', name='Issue cover').count() == 0
        second.close()
    with urllib.request.urlopen(url + '/shelf-data.js') as response:
        raw = response.read().decode()
    blank = json.loads(raw[len('window.SHELF_DATA='):].strip().rstrip(';'))
    blank['issues'] = []
    page = browser.new_page(viewport={'width': 390, 'height': 844}, has_touch=True, is_mobile=True)
    page.route('**/shelf-data.js', lambda route: route.fulfill(status=200, content_type='application/javascript',
               body='window.SHELF_DATA=' + json.dumps(blank) + ';'))
    page.goto(url, wait_until='domcontentloaded')
    page.get_by_role('button', name='The Magazine Rack').click()
    rack = page.get_by_role('region', name='The Magazine Rack')
    assert 'No issues yet' in rack.inner_text()
    assert rack.get_by_role('button', name="See today's cover again").count() == 0
    browser.close()
print('cover, reload, rack, verdicts, read-only picks and touch geometry passed at three sizes')
