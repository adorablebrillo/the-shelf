#!/usr/bin/env python3
"""The book brew tab (THS-37 piece 2) — the server contract behind
/api/interests, shared with the survey (the other writer of these routes):
the page reads a payload the server shapes (never the raw file), saves
through the same helpers, and asks /api/interests/split for the mix the run
would pick.

Run: cd container && python3 -m unittest test_bookameter

CFG_DIR must be set BEFORE importing server (the module resolves its config
paths at import time), so the suite runs against a throwaway volume.
"""
import json
import os
import tempfile
import unittest

TMP = tempfile.mkdtemp(prefix='shelf-bookameter-test-')
os.environ['CFG_DIR'] = TMP

import server  # noqa: E402


def _clear():
    if os.path.exists(server.INTERESTS):
        os.remove(server.INTERESTS)


class LoadTests(unittest.TestCase):
    """A blank install: the tab reads the same defaults the run would make."""

    def setUp(self):
        _clear()

    def test_blank_volume_reads_the_default_book_brew(self):
        d = server.load_interests()
        self.assertEqual(d['name'], 'The book brew')
        self.assertEqual(d['picks'], 12)
        self.assertEqual(d['never'], ['cowboys'])
        self.assertEqual([i['label'] for i in d['interests']],
                         ['Sport romance', 'Romantasy', 'Contemporary romance'])
        self.assertFalse(os.path.exists(server.INTERESTS))

    def _volume_with_name(self, name):
        doc = server.load_interests()
        if name is None:
            doc.pop('name', None)
        else:
            doc['name'] = name
        server.save_interests(doc)
        return open(server.INTERESTS).read()

    def test_an_old_default_name_shows_the_new_name_and_the_file_is_untouched(self):
        raw = self._volume_with_name('Book-a-meter')
        self.assertEqual(server.interests_payload(server.load_interests())['name'], 'The book brew')
        self.assertEqual(open(server.INTERESTS).read(), raw)
        self.assertEqual(json.loads(raw)['name'], 'Book-a-meter')

    def test_a_file_with_no_name_shows_the_new_name(self):
        self._volume_with_name(None)
        self.assertEqual(server.interests_payload(server.load_interests())['name'], 'The book brew')

    def test_a_custom_name_is_kept_through_the_payload_and_a_save(self):
        self._volume_with_name('My taste')
        self.assertEqual(server.interests_payload(server.load_interests())['name'], 'My taste')
        doc = server.interests_save({'name': 'My taste', 'interests': []})
        self.assertEqual(doc['name'], 'My taste')

    def test_a_save_with_no_name_files_the_new_default(self):
        self.assertEqual(server.interests_save({'interests': []})['name'], 'The book brew')

    def test_the_payload_shapes_what_the_page_reads(self):
        p = server.interests_payload(server.load_interests())
        self.assertEqual(p['name'], 'The book brew')
        self.assertEqual(p['picks'], 12)
        self.assertEqual(p['never'], ['cowboys'])
        self.assertIsNone(p['season_goal'])
        self.assertIsNone(p['surveyed'])
        self.assertTrue(p['need_survey'])
        self.assertTrue(isinstance(p['catalog'], list))
        self.assertEqual([i['id'] for i in p['interests']], ['sport', 'romantasy', 'contemp'])
        first = p['interests'][0]
        self.assertEqual((first['label'], first['kind'], first['dial'], first['mode'], first['romance']),
                         ('Sport romance', 'story', 'into it', 'new', True))
        self.assertEqual(first['reading'], [])
        # the computed mix, by the same rule the run uses
        self.assertEqual([s['n'] for s in p['split']], [4, 4, 4])


class SaveTests(unittest.TestCase):
    """A save goes through the same helpers the survey uses: the page sends
    its answers, the server bounds them and writes the file the runs read."""

    def setUp(self):
        _clear()

    def test_save_round_trips_through_the_payload(self):
        doc = server.interests_save({
            'name': 'The book brew', 'picks': 9, 'never': ['graphic violence'],
            'surveyed': '2026-11-18',
            'interests': [
                {'id': 'sport', 'label': 'Sport romance', 'kind': 'story',
                 'dial': 'obsessed', 'mode': 'new'},
                {'id': 'baby', 'label': 'Baby development', 'kind': 'topic',
                 'dial': 'curious', 'mode': 'both',
                 'reading': [{'title': 'Cribsheet', 'author': 'Emily Oster'}]},
            ]})
        self.assertEqual(doc['surveyed'], '2026-11-18')
        self.assertEqual(server.load_interests(), doc)
        p = server.interests_payload(doc)
        self.assertFalse(p['need_survey'])
        self.assertEqual(p['picks'], 9)
        self.assertEqual(p['interests'][1]['reading'],
                         [{'title': 'Cribsheet', 'author': 'Emily Oster'}])
        # a later save without surveyed leaves the old date alone (a Settings
        # tab save must never un-answer the survey)
        doc2 = server.interests_save({'interests': doc['interests']})
        self.assertEqual(doc2['surveyed'], '2026-11-18')

    def test_junk_entries_are_skipped_and_defaults_fill_the_rest(self):
        doc = server.interests_save({
            'picks': 999, 'never': ['Cowboys & Westerns', '', 7],
            'interests': [
                {'id': 'sport', 'label': 'Sport romance', 'kind': 'weird',
                 'dial': 'zany', 'mode': 'sometimes'},
                {'id': 'x', 'label': ''},           # no name: skipped
                'not an interest',                  # skipped
                {'id': '', 'label': 'no id'},       # skipped
            ]})
        self.assertEqual(doc['picks'], 60)                       # clamped
        # a never word is a word: the loop keeps what survives the clean
        self.assertEqual(doc['never'], ['cowboys & westerns', '7'])
        self.assertEqual([i['id'] for i in doc['interests']], ['sport'])
        i = doc['interests'][0]
        self.assertEqual(i['kind'], 'topic')   # an unknown kind is a real-life topic
        self.assertEqual(i['dial'], 'into it')                   # the run's fallback
        self.assertEqual(i['mode'], 'both')    # a topic's mode is both by default
        self.assertTrue(i['romance'])                            # the catalog decides
        self.assertEqual(i['reading'], [])

    def test_search_words_already_on_the_volume_win(self):
        server.save_interests({'v': 1, 'name': 'The book brew', 'picks': 12,
                               'never': [], 'season_goal': None,
                               'interests': [{'id': 'baby', 'label': 'Baby development',
                                              'kind': 'topic', 'terms': ['infant sleep']}]})
        doc = server.interests_save({
            'interests': [{'id': 'baby', 'label': 'Baby development', 'kind': 'topic'}]})
        self.assertEqual(doc['interests'][0]['terms'], ['infant sleep'])

    def test_split_comes_from_the_same_rule_the_run_uses(self):
        server.interests_save({'picks': 12, 'interests': [
            {'id': 'sport', 'label': 'Sport romance', 'kind': 'story', 'dial': 'obsessed'},
            {'id': 'romantasy', 'label': 'Romantasy', 'kind': 'story', 'dial': 'curious'},
            {'id': 'baby', 'label': 'Baby development', 'kind': 'topic', 'dial': 'off'}]})
        r = server.interests_split(server.load_interests())
        self.assertEqual([(s['id'], s['n']) for s in r], [('sport', 9), ('romantasy', 3)])

    def test_interest_name_resolves_id_and_label(self):
        server.interests_save({'interests': [
            {'id': 'baby', 'label': 'Baby development', 'kind': 'topic'}]})
        self.assertEqual(server._interest_name('baby'), 'baby development')
        self.assertEqual(server._interest_name('Baby Development'), 'baby development')
        self.assertEqual(server._interest_name('sourdough'), 'sourdough')  # unknown stays
        self.assertEqual(server._interest_name(''), '')


if __name__ == '__main__':
    unittest.main()


class FollowBabysAgeTests(unittest.TestCase):
    """The accepted book brew plan (THS-37, question 3 and piece 4): the
    reader can follow her baby's age, and the file keeps only the birth
    month and year. The book brew tab sets, changes and clears it; a save
    that does not name the birth keeps it."""

    def setUp(self):
        _clear()
        doc = server.load_interests()
        doc['interests'].append({'id': 'baby', 'label': 'Baby development', 'kind': 'topic',
                                 'dial': 'into it', 'mode': 'both'})
        server.save_interests(doc)

    def _tab_save(self, **baby):
        """What the tab posts: the payload it read, with the baby card's
        fields changed."""
        body = server.interests_payload(server.load_interests())
        for i in body['interests']:
            if i['id'] == 'baby':
                i.update(baby)
        server.interests_save(body)
        return [i for i in json.loads(open(server.INTERESTS).read())['interests']
                if i['id'] == 'baby'][0]

    def test_the_tab_sets_the_birth_month_and_year(self):
        self.assertEqual(self._tab_save(birth='2026-05').get('birth'), '2026-05')

    def test_a_save_without_the_birth_keeps_it(self):
        self._tab_save(birth='2026-05')
        body = server.interests_payload(server.load_interests())
        for i in body['interests']:
            i.pop('birth', None)
            if i['id'] == 'baby':
                i['dial'] = 'obsessed'
        server.interests_save(body)
        baby = [i for i in server.load_interests()['interests'] if i['id'] == 'baby'][0]
        self.assertEqual((baby['dial'], baby.get('birth')), ('obsessed', '2026-05'))

    def test_turning_the_switch_off_clears_the_birth(self):
        self._tab_save(birth='2026-05')
        self.assertNotIn('birth', self._tab_save(birth=''))

    def test_a_value_that_is_not_a_month_and_year_keeps_the_old_one(self):
        self._tab_save(birth='2026-05')
        for bad in ('2026-13', '2026-05-14', 'May 2026', 7):
            self.assertEqual(self._tab_save(birth=bad).get('birth'), '2026-05', bad)

    def test_a_story_interest_takes_no_birth(self):
        body = server.interests_payload(server.load_interests())
        body['interests'][0]['birth'] = '2026-05'
        server.interests_save(body)
        self.assertNotIn('birth', server.load_interests()['interests'][0])

    def test_the_payload_names_the_age_and_stage(self):
        """A baby born in May 2026 is 4 months old in September 2026: the
        plan's 4-6 months stage."""
        self._tab_save(birth='2026-05')
        import interests as m
        real = m.date
        class Sept(real):
            @classmethod
            def today(cls):
                return real(2026, 9, 20)
        m.date = Sept
        try:
            baby = [i for i in server.interests_payload(server.load_interests())['interests']
                    if i['id'] == 'baby'][0]
        finally:
            m.date = real
        self.assertEqual((baby['birth'], baby['months_old'], baby['stage']['name']),
                         ('2026-05', 4, '4–6 months'))


class BirthSaveRuleTests(unittest.TestCase):
    """The rule the switch relies on, checked on every case in its bound: after
    a save, an interest's birth is the month and year the page sent when it
    sent one (on a real-life interest only), no birth field when it sent an empty
    value, and the old birth when it sent no birth or a value that is not a
    month and year. Bound: no birth or a birth on file; the birth left out,
    null, empty, every "YYYY-MM" from 2020 to 2027 with months 00 to 13, and
    five other shapes; a topic and a story interest."""

    SHAPES = ('2026-5', '2026-05-14', 'May 2026', ' 2026-05', 202605)

    def test_every_case(self):
        sends = [('left out',), (None,), ('',)]
        sends += [('%04d-%02d' % (y, mo),) for y in range(2020, 2028) for mo in range(0, 14)]
        sends += [(s,) for s in self.SHAPES]
        cases = 0
        for kind in ('topic', 'story'):
            for old in (None, '2025-11'):
                for (sent,) in sends:
                    _clear()
                    doc = server.load_interests()
                    i = {'id': 'baby', 'label': 'Baby development', 'kind': kind,
                         'dial': 'into it', 'mode': 'both'}
                    if old:
                        i['birth'] = old
                    doc['interests'] = [i]
                    server.save_interests(doc)
                    body = {'interests': [{'id': 'baby', 'label': 'Baby development',
                                           'kind': kind, 'dial': 'into it', 'mode': 'both'}]}
                    if sent != 'left out':
                        body['interests'][0]['birth'] = sent
                    server.interests_save(body)
                    saved = json.loads(open(server.INTERESTS).read())['interests'][0]
                    got = saved.get('birth')
                    # the rule, worked out from the sent value, not from the code
                    whole = (isinstance(sent, str) and len(sent) == 7 and sent[4] == '-'
                             and sent[:4].isdigit() and sent[5:].isdigit()
                             and 1 <= int(sent[5:]) <= 12)
                    if kind == 'topic' and sent in (None, ''):
                        want = None
                    elif kind == 'topic' and whole:
                        want = sent
                    else:
                        want = old
                    self.assertEqual(got, want, (kind, old, sent))
                    if want is None:
                        self.assertNotIn('birth', saved, (kind, old, sent))
                    cases += 1
        self.assertEqual(cases, 2 * 2 * (3 + 8 * 14 + len(self.SHAPES)))
