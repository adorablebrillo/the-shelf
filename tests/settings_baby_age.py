#!/usr/bin/env python3
"""The book brew tab can follow the baby's age.

The accepted interests plan (THS-37, question 3 and piece 4) puts a "Follow
my baby's age" switch on the Baby development interest. The file keeps only
the birth month and year, and the run picks books for the baby's stage. This
test turns the switch on, picks a month and a year, reloads the page to see
the saved birth and its stage, then turns the switch off and sees the birth
cleared from the file.

Run: python3 tests/settings_baby_age.py http://127.0.0.1:8811 [evidence-dir]
Serve a made-up shelf (see verify-the-shelf) whose book brew has a Baby
development interest with no birth. The test saves through the real server,
so never point it at a reader's own shelf. Requires Python Playwright and
Chromium; set CHROME_PATH when Playwright's own Chromium is not installed.
With an evidence dir, it also writes pictures of the baby card.
"""
import datetime
import json
import os
import sys
import urllib.request
from playwright.sync_api import sync_playwright

url = sys.argv[1].rstrip('/')
evidence = sys.argv[2] if len(sys.argv) > 2 else None


def saved_baby():
    with urllib.request.urlopen(url + '/api/interests') as r:
        d = json.load(r)
    return [i for i in d['interests'] if i['id'] == 'baby'][0]


def open_tab(page):
    page.goto(url, wait_until='networkidle')
    page.get_by_role('button', name='Settings').first.click()
    page.locator('#tab-bookameter').click()
    page.wait_for_selector('#bm-card-baby')


def shot(page, name):
    if evidence:
        page.locator('#bm-card-baby').screenshot(path=os.path.join(evidence, name))


# a baby born four months ago, by calendar month: the plan's 4-6 months stage
today = datetime.date.today()
y, m = divmod(today.year * 12 + today.month - 1 - 4, 12)
born_year, born_month = y, m + 1

with sync_playwright() as p:
    options = {'headless': True}
    if os.environ.get('CHROME_PATH'):
        options['executable_path'] = os.environ['CHROME_PATH']
    browser = p.chromium.launch(**options)
    try:
        page = browser.new_page(viewport={'width': 1280, 'height': 900}, reduced_motion='reduce')
        open_tab(page)
        assert 'birth' not in saved_baby(), 'start from a Baby development interest with no birth'

        # 1. The switch is on the Baby development card, off, and no other card has one.
        switch = page.get_by_label("Follow my baby’s age")
        assert switch.count() == 1, f'expected one switch, found {switch.count()}'
        assert not switch.is_checked()
        assert page.locator('#bm-card-baby #bm-age-on-baby').count() == 1
        shot(page, 'baby-age-off.png')
        print('PASS the Baby development card has the switch, off', flush=True)

        # 2. Turning it on asks for the month and year, and saves nothing yet.
        switch.check()
        page.get_by_label('Birth month').wait_for()
        assert 'Choose the month and year' in page.locator('#bm-card-baby').inner_text()
        page.get_by_label('Birth month').select_option(str(born_month))
        assert 'birth' not in saved_baby(), 'a month alone was saved'
        print('PASS the switch asks for the month and year; a month alone saves nothing', flush=True)

        # 3. Choosing the year saves the month and year and names the stage.
        page.get_by_label('Birth year').select_option(str(born_year))
        page.wait_for_function("() => document.querySelector('#bm-msg').textContent.startsWith('saved')")
        want = '%04d-%02d' % (born_year, born_month)
        assert saved_baby().get('birth') == want, saved_baby()
        text = page.locator('#bm-card-baby').inner_text()
        assert '4 months old' in text and '4–6 months stage' in text, text
        print('PASS the birth is saved as', want, 'and the card names the 4-6 months stage', flush=True)

        # 4. A reload reads it back from the server, with the switch still on.
        open_tab(page)
        assert page.get_by_label("Follow my baby’s age").is_checked()
        assert page.get_by_label('Birth month').input_value() == str(born_month)
        assert page.get_by_label('Birth year').input_value() == str(born_year)
        shot(page, 'baby-age-on.png')
        print('PASS a reload shows the saved month, year and stage', flush=True)

        # 5. A dial change keeps the birth.
        page.locator('#bm-card-baby button[data-act=dial][data-v=obsessed]').click()
        page.wait_for_function("() => document.querySelector('#bm-msg').textContent.startsWith('saved')")
        baby = saved_baby()
        assert (baby['dial'], baby.get('birth')) == ('obsessed', want), baby
        print('PASS a dial change keeps the birth', flush=True)

        # 6. Turning the switch off clears the birth from the file.
        page.locator('#bm-msg').evaluate("e => e.textContent = ''")
        page.get_by_label("Follow my baby’s age").uncheck()
        page.wait_for_function("() => document.querySelector('#bm-msg').textContent.startsWith('saved')")
        assert 'birth' not in saved_baby(), saved_baby()
        open_tab(page)
        assert not page.get_by_label("Follow my baby’s age").is_checked()
        print('PASS turning the switch off clears the birth', flush=True)
        page.close()
    finally:
        browser.close()
