#!/usr/bin/env python3
"""The Evening Café: the page's colours are named values.

Intent (the approved Evening Café plan): the colours of the page come from
named values, so Daylight can stay exactly as it was and Evening can give
each season a dark palette. This reads design/app.html as text and checks:
no colour is written as a fixed value outside the named-value block in the
head (the one exception is the home-screen theme-color meta, which is read
before any style); every named value the page uses is defined for Daylight;
and every value Evening sets is one Daylight defines (a typo there would
leave a colour stuck in one look).
Run: cd pipeline && python3 -m unittest test_looks
"""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = open(os.path.join(HERE, 'design', 'app.html')).read()

COLOUR = re.compile(r'(?<!&)#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b(?![\w-])|rgba?\(\s*\d')
BLOCK = re.search(r'<style id="the-looks">(.*?)</style>', PAGE, re.S)
ROOT = re.search(r':root\{(.*?)\n  \}', BLOCK.group(1), re.S) if BLOCK else None


def names(css):
    return set(re.findall(r'(--[\w-]+)\s*:', css))


class TestNamedColours(unittest.TestCase):
    def test_the_named_value_block_is_in_the_head(self):
        self.assertIsNotNone(BLOCK, 'no <style id="the-looks"> block')
        self.assertLess(PAGE.index('<style id="the-looks">'), PAGE.index('</head>'))
        self.assertIsNotNone(ROOT, 'the block has no :root list')

    def test_no_fixed_colour_outside_the_named_values(self):
        rest = PAGE.replace(BLOCK.group(0), '')
        left = []
        for m in COLOUR.finditer(rest):
            line = rest[rest.rfind('\n', 0, m.start()) + 1:rest.find('\n', m.end())]
            if 'name="theme-color"' in line or 'url(#' in line[max(0, m.start() - rest.rfind('\n', 0, m.start()) - 6):]:
                continue
            # a season's corner colours arrive from the data (c.recent), not from the page
            if "'rgba('+" in line:
                continue
            left.append(line.strip()[:120])
        self.assertEqual(left, [], 'fixed colours outside the named values')

    def test_every_named_colour_the_page_uses_is_defined(self):
        defined = names(ROOT.group(1))
        # set on an element by the page itself (the corner, the lights, the bookcase)
        local = names(PAGE.replace(BLOCK.group(0), '')) | {'--ev-co', '--ev-ci', '--ev-cb', '--ev-ce', '--ev-cq', '--ev-cr', '--ev-crl'}
        used = set(re.findall(r'var\((--[\w-]+)', PAGE))
        self.assertEqual(sorted(used - defined - local - names(BLOCK.group(1))), [])

    def test_evening_only_changes_named_values_daylight_has(self):
        defined = names(ROOT.group(1))
        evening = set()
        for sel, body in re.findall(r'(html\[data-look="evening"\][^{]*)\{(.*?)\}', BLOCK.group(1), re.S):
            if ' ' in sel.strip():
                continue  # a rule for an element (body, the corner, the drawings), not the palette
            evening |= {n for n in names(body) if not n.startswith('--ev-')}
        self.assertTrue(evening, 'no evening palette found')
        self.assertEqual(sorted(evening - defined), [])

    def test_each_season_has_its_own_evening_tint(self):
        tints = {}
        for season, body in re.findall(r'html\[data-look="evening"\]\[data-season="(\w+)"\]\{(.*?)\}', BLOCK.group(1), re.S):
            tints[season] = re.search(r'--ev-paper:(#[0-9A-Fa-f]{6})', body).group(1)
        self.assertEqual(sorted(tints), ['autumn', 'christmas', 'spring', 'summer', 'winter'])
        self.assertEqual(len(set(tints.values())), 5, tints)


if __name__ == '__main__':
    unittest.main()
