#!/usr/bin/env python3
"""The first visit's tasting flight (THS-72's accepted plan). These tests own
its intents:
  · the flight holds 9 books, three per interest for a usual three-interest
    brew (the captain's answer), shared evenly over the interests whose dial
    is on, the strongest dials first when 9 does not divide;
  · a flight book is rated 4.0 or more by 100 readers or more, is not on her
    shelf, and passes the never list and, for a romance interest, the M/F
    rule — the run's own screens;
  · a dial changes only when she accepts a suggestion, and a suggestion moves
    one dial one step, never past obsessed and never below curious.
Run from pipeline/:  python3 -m unittest test_flight -v
"""
import json
import os
import random
import unittest

import flight
import interests

HERE = os.path.dirname(os.path.abspath(__file__))
# one real Apple Books reading: the search "romantasy", ebooks, US store
ROMANTASY = json.load(open(os.path.join(HERE, 'testdata', 'apple-search-romantasy.json')))['results']
DIALS = ('off', 'curious', 'into it', 'obsessed')


def brew(*dials, never=()):
    """A book brew with one interest per dial, ids i0, i1, ..."""
    return {'never': list(never), 'interests': [
        {'id': 'i%d' % k, 'label': 'Interest %d' % k, 'kind': 'story', 'dial': d, 'romance': False}
        for k, d in enumerate(dials)]}


class Shares(unittest.TestCase):
    def test_three_interests_get_three_each(self):
        doc = interests.defaults()   # a blank install: three romance interests, each into it
        self.assertEqual([(i['id'], k) for i, k in flight.shares(doc)],
                         [('sport', 3), ('romantasy', 3), ('contemp', 3)])

    def test_the_strongest_dial_takes_the_remainder(self):
        doc = brew('curious', 'obsessed')
        self.assertEqual([(i['id'], k) for i, k in flight.shares(doc)], [('i1', 5), ('i0', 4)])

    def test_an_interest_turned_off_gets_none(self):
        doc = brew('off', 'into it')
        self.assertEqual([(i['id'], k) for i, k in flight.shares(doc)], [('i1', 9)])

    def test_shares_add_up_bounded(self):
        """Formal verification, bounded check: every brew of up to 5
        interests (each dial off, curious, into it or obsessed) and every
        flight size from 0 to 12. The shares add up to the size when an
        interest is on, and to nothing when none is; when there are at least
        as many books as interests on, every interest on gets a book and no
        two differ by more than one; a stronger dial never gets fewer books
        than a weaker one; an interest turned off gets none."""
        import itertools
        cases = 0
        for k in range(0, 6):
            for dials in itertools.product(DIALS, repeat=k):
                doc = brew(*dials)
                on = [d for d in dials if d != 'off']
                for n in range(0, 13):
                    got = flight.shares(doc, n)
                    cases += 1
                    by = {i['id']: s for i, s in got}
                    self.assertEqual(sum(by.values()), n if on else 0, (dials, n))
                    for idx, d in enumerate(dials):
                        if d == 'off':
                            self.assertNotIn('i%d' % idx, by, (dials, n))
                    if on and n >= len(on):
                        self.assertEqual(len(by), len(on), (dials, n))
                        self.assertLessEqual(max(by.values()) - min(by.values()), 1, (dials, n))
                    for a, b in itertools.combinations(range(len(dials)), 2):
                        da, db = DIALS.index(dials[a]), DIALS.index(dials[b])
                        sa, sb = by.get('i%d' % a, 0), by.get('i%d' % b, 0)
                        if dials[a] != 'off' and dials[b] != 'off':
                            if da > db:
                                self.assertGreaterEqual(sa, sb, (dials, n))
                            if db > da:
                                self.assertGreaterEqual(sb, sa, (dials, n))
        self.assertEqual(cases, sum(4 ** k for k in range(6)) * 13)


class Pour(unittest.TestCase):
    def setUp(self):
        self.doc = {'never': [], 'interests': [
            {'id': 'romantasy', 'label': 'Romantasy', 'kind': 'story', 'dial': 'into it', 'romance': True}]}

    def test_a_real_search_pours_the_best_loved_rated_books(self):
        out = flight.pour(self.doc, {'romantasy': ROMANTASY}, set())
        # the reading holds seven books rated 4.0+ by 100+ readers; the most
        # readers first: 8559, 3933, 3203, 1854, 1308, 578, 490 — the share is 9
        self.assertEqual([b['title'] for b in out['books']],
                         ['Throne of Glass', 'Quicksilver', 'Bride', 'Powerless', 'Alchemised',
                          'Kiss of the Basilisk', 'Parched'])
        self.assertEqual(out['short'], [{'id': 'romantasy', 'label': 'Romantasy', 'found': 7, 'share': 9}])
        self.assertEqual({b['interest'] for b in out['books']}, {'romantasy'})

    def test_a_book_on_her_shelf_is_never_poured(self):
        out = flight.pour(self.doc, {'romantasy': ROMANTASY}, {'throneofglass--sarahjmaas'})
        self.assertNotIn('Throne of Glass', [b['title'] for b in out['books']])

    def test_a_never_word_drops_a_book(self):
        self.doc['never'] = ['basilisk']
        out = flight.pour(self.doc, {'romantasy': ROMANTASY}, set())
        self.assertNotIn('Kiss of the Basilisk', [b['title'] for b in out['books']])

    def test_the_mf_rule_holds_for_a_romance_interest_only(self):
        mm = dict(ROMANTASY[0], trackName='Ice Kings: An MM Hockey Romance', artistName='A. Writer',
                  averageUserRating=4.5, userRatingCount=5000)
        out = flight.pour(self.doc, {'romantasy': [mm]}, set())
        self.assertEqual(out['books'], [])
        self.doc['interests'][0]['romance'] = False
        out = flight.pour(self.doc, {'romantasy': [mm]}, set())
        self.assertEqual([b['title'] for b in out['books']], ['Ice Kings: An MM Hockey Romance'])

    def test_a_boxed_set_is_not_one_book(self):
        box = dict(ROMANTASY[0], trackName='Clover Park Boxed Set Books 1-3', artistName='K. Writer',
                   averageUserRating=4.5, userRatingCount=1047)
        self.assertEqual(flight.pour(self.doc, {'romantasy': [box]}, set())['books'], [])

    def test_one_book_an_author(self):
        a = dict(ROMANTASY[0], trackName='Book One', artistName='Same Writer', averageUserRating=4.5, userRatingCount=900)
        b = dict(a, trackName='Book Two', userRatingCount=800)
        out = flight.pour(self.doc, {'romantasy': [a, b]}, set())
        self.assertEqual([x['title'] for x in out['books']], ['Book One'])

    def test_pourable_property(self):
        """Formal verification, property test (seed 72, 3000 cases): each case
        is a brew of 1 to 4 interests (any dial, romance or not, 0 to 2 never
        words) and, for each, 0 to 40 search results drawn from the real
        reading with the rating, the rating count, the title and the author
        varied (no rating, 3.9, 4.0, 5; 0, 99, 100 readers; never words and
        M/F markers put in the title; repeated authors) and a shelf holding a
        random part of them. Checked against the rule, worked out apart from
        the code: no poured book is rated under 4.0 or by fewer than 100
        readers, none is on the shelf, none holds a never word in its title,
        none on a romance interest carries an MM marker, no book is poured
        twice, no interest gets more than its share, and the flight holds at
        most 9 books."""
        rnd = random.Random(72)
        words = ['dragon', 'cowboy', 'vampire', 'hockey']
        for case in range(3000):
            k = rnd.randint(1, 4)
            doc = {'never': rnd.sample(words, rnd.randint(0, 2)), 'interests': []}
            results, shelf = {}, set()
            for j in range(k):
                doc['interests'].append({'id': 'i%d' % j, 'label': 'I%d' % j, 'kind': 'story',
                                         'dial': rnd.choice(DIALS), 'romance': rnd.random() < .5})
                rows = []
                for _ in range(rnd.randint(0, 40)):
                    it = dict(rnd.choice(ROMANTASY))
                    r = rnd.choice([None, 3.9, 4.0, 4.5, 5])
                    if r is None:
                        it.pop('averageUserRating', None)
                    else:
                        it['averageUserRating'] = r
                    it['userRatingCount'] = rnd.choice([0, 99, 100, 101, 5000])
                    if rnd.random() < .3:
                        it['trackName'] = it['trackName'] + ' ' + rnd.choice(words + ['MM Romance', 'Saga'])
                    if rnd.random() < .3:
                        it['artistName'] = rnd.choice(['Same Writer', 'Other Writer', it['artistName']])
                    rows.append(it)
                    if rnd.random() < .2:
                        shelf.add(flight.from_apple(it)['id'])
                results['i%d' % j] = rows
            out = flight.pour(doc, results, shelf)
            share = {i['id']: s for i, s in flight.shares(doc)}
            seen, per = set(), {}
            self.assertLessEqual(len(out['books']), 9)
            romance = {i['id']: i['romance'] for i in doc['interests']}
            for b in out['books']:
                low = b['title'].lower()
                self.assertGreaterEqual(b['rating'], 4.0, (case, b))
                self.assertGreaterEqual(b['rating_count'], 100, (case, b))
                self.assertNotIn(b['id'], shelf, case)
                self.assertFalse(any(w in low for w in doc['never']), (case, b['title'], doc['never']))
                if romance[b['interest']]:
                    self.assertNotIn('mm romance', low, case)
                self.assertNotIn(b['id'], seen, case)
                seen.add(b['id'])
                per[b['interest']] = per.get(b['interest'], 0) + 1
            for iid, n in per.items():
                self.assertLessEqual(n, share.get(iid, 0), case)


class Lean(unittest.TestCase):
    def test_two_loved_turns_an_interest_up_one_step(self):
        doc = brew('into it')
        got = flight.lean(doc, [{'interest': 'i0', 's': 'loved'}, {'interest': 'i0', 's': 'loved'}])
        self.assertEqual(got, [{'id': 'i0', 'label': 'Interest 0', 'dial': 'into it', 'to': 'obsessed',
                                'way': 'up', 'score': 4}])

    def test_a_mixed_taste_keeps_the_dial(self):
        doc = brew('into it')
        marks = [{'interest': 'i0', 's': 'loved'}, {'interest': 'i0', 's': 'skip'}, {'interest': 'i0', 's': 'want'}]
        self.assertEqual(flight.lean(doc, marks), [])

    def test_lean_bounded(self):
        """Formal verification, bounded check: every dial, and every set of
        up to 4 marks on one interest from loved, want, read, not for me and
        not sure (an unknown verdict), run on the real lean(). A suggestion
        moves the dial exactly one step; up only when the marks add to 3 or
        more (loved 2, want 1, read 1, not for me -2), down only at -3 or
        less; never past obsessed, never below curious; and lean() writes
        nothing to the book brew it is given."""
        import copy
        import itertools
        weight = {'loved': 2, 'want': 1, 'read': 1, 'skip': -2, '': 0}
        cases = 0
        for dial in DIALS:
            for k in range(0, 5):
                for marks in itertools.product(['loved', 'want', 'read', 'skip', ''], repeat=k):
                    doc = brew(dial)
                    before = copy.deepcopy(doc)
                    got = flight.lean(doc, [{'interest': 'i0', 's': m} for m in marks])
                    cases += 1
                    self.assertEqual(doc, before)
                    score = sum(weight[m] for m in marks)
                    d = DIALS.index(dial)
                    if score >= 3 and d < 3:
                        want = [DIALS[d + 1]]
                    elif score <= -3 and d > 1:
                        want = [DIALS[d - 1]]
                    else:
                        want = []
                    self.assertEqual([g['to'] for g in got], want, (dial, marks))
        self.assertEqual(cases, 4 * sum(5 ** k for k in range(5)))


if __name__ == '__main__':
    unittest.main()
