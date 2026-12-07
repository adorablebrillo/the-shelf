#!/usr/bin/env python3
"""The first visit over the server (THS-72's accepted plan). These tests own
the intents:
  · the first visit greets a new install only: the survey is owed and the
    shelf holds no marked or added book; a shelf with books keeps the survey
    alone (GET /api/interests, first_visit);
  · the tasting flight pours from Apple Books' answers for her turned-up
    interests and never pours a book already on her shelf; a failed search
    leaves its interest short, and only every search failing is an error;
  · pouring her marks suggests and saves nothing (POST /api/flight/pour);
  · an accepted suggestion sets that one dial and keeps every other answer of
    the book brew (POST /api/interests/dial); the server holds the flight's
    rule too: one step from the dial the suggestion saw, never off, and never
    over a dial she changed since.
Run: cd container && python3 -m unittest test_first_visit -v

CFG_DIR must be set BEFORE importing server (the module resolves its config
paths at import time), so the suite runs against a throwaway volume.
"""
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

TMP = tempfile.mkdtemp(prefix='shelf-first-visit-test-')
os.environ['CFG_DIR'] = TMP

import server  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
# one real Apple Books reading of the search "romantasy" (ebooks, US store)


def text(path):
    with open(path) as f:
        return f.read()


APPLE = text(os.path.join(HERE, '..', 'pipeline', 'testdata', 'apple-search-romantasy.json'))


def clean():
    for p in (server.INTERESTS, server.STATE, server.ADDED):
        if os.path.exists(p):
            os.remove(p)


def surveyed():
    """A shelf that answered the survey: the three romance interests."""
    server.interests_save({'name': 'The book brew', 'picks': 12, 'never': ['cowboys'],
                           'season_goal': 6, 'surveyed': '2026-12-01', 'interests': [
                               {'id': i, 'label': l, 'kind': 'story', 'dial': 'into it', 'mode': 'new', 'reading': []}
                               for i, l in (('sport', 'Sport romance'), ('romantasy', 'Romantasy'),
                                            ('contemp', 'Contemporary romance'))]})


class Api(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = ThreadingHTTPServer(('127.0.0.1', 0), server.H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.base = 'http://127.0.0.1:%d' % cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def setUp(self):
        clean()

    def call(self, path, body=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, method='GET' if body is None else 'POST',
                                     headers={'Content-Type': 'application/json'})
        try:
            r = urllib.request.urlopen(req, timeout=5)
            return r.status, json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode())


class FirstVisitTests(Api):
    def test_a_new_install_gets_the_first_visit(self):
        code, j = self.call('/api/interests')
        self.assertEqual(code, 200)
        self.assertTrue(j['need_survey'])
        self.assertTrue(j['first_visit'])

    def test_a_shelf_with_a_marked_book_keeps_the_survey_alone(self):
        self.call('/api/state', {'states': {'cold-snap--tessa-rhine': {'s': 'loved', 't': 1796000000000}}})
        code, j = self.call('/api/interests')
        self.assertTrue(j['need_survey'])
        self.assertFalse(j['first_visit'])

    def test_a_shelf_with_an_added_book_keeps_the_survey_alone(self):
        server.save_added({'books': [{'id': 'cold-snap--tessa-rhine', 'title': 'Cold Snap', 'author': 'Tessa Rhine'}]})
        self.assertFalse(self.call('/api/interests')[1]['first_visit'])

    def test_a_taken_back_mark_leaves_the_shelf_new(self):
        self.call('/api/state', {'states': {'cold-snap--tessa-rhine': {'s': 'want', 't': 1796000000000}}})
        self.call('/api/state', {'states': {'cold-snap--tessa-rhine': {'s': None, 't': 1796000000001}}})
        self.assertTrue(self.call('/api/interests')[1]['first_visit'])

    def test_a_surveyed_shelf_gets_no_visit(self):
        surveyed()
        j = self.call('/api/interests')[1]
        self.assertFalse(j['need_survey'])
        self.assertFalse(j['first_visit'])


class FlightTests(Api):
    def test_the_flight_pours_and_skips_her_shelf(self):
        surveyed()
        self.call('/api/state', {'states': {'throneofglass--sarahjmaas': {'s': 'read', 't': 1796000000000}}})
        asked = []
        out = server.flight_books(get_text=lambda url: asked.append(url) or APPLE)
        # three interests, two searches each, every one on Apple Books' ebooks
        self.assertEqual(len(asked), 6)
        self.assertTrue(all(u.startswith('https://itunes.apple.com/search?') and 'media=ebook' in u for u in asked))
        titles = [b['title'] for b in out['books']]
        self.assertNotIn('Throne of Glass', titles)
        self.assertEqual(len(titles), len(set(titles)))
        # every search answered the same 7 pourable books, less the one on
        # her shelf: 6 to share over 9 places, the first interests first
        self.assertEqual(len(titles), 6)
        self.assertEqual([(s['id'], s['found']) for s in out['short']], [('contemp', 0)])

    def test_one_failed_search_leaves_the_flight_poured(self):
        surveyed()
        n = {'k': 0}

        def flaky(url):
            n['k'] += 1
            if n['k'] == 1:
                raise OSError('timed out')
            return APPLE
        self.assertTrue(server.flight_books(get_text=flaky)['books'])

    def test_every_search_failing_is_an_error(self):
        surveyed()

        def down(url):
            raise OSError('no route')
        with self.assertRaises(RuntimeError):
            server.flight_books(get_text=down)

    def test_pouring_her_marks_suggests_and_saves_nothing(self):
        surveyed()
        before = text(server.INTERESTS)
        code, j = self.call('/api/flight/pour', {'marks': [
            {'interest': 'romantasy', 's': 'loved'}, {'interest': 'romantasy', 's': 'want'},
            {'interest': 'sport', 's': 'skip'}, {'interest': 'sport', 's': ['loved']}]})
        self.assertEqual(code, 200)
        self.assertEqual(j['suggest'], [{'id': 'romantasy', 'label': 'Romantasy', 'dial': 'into it',
                                         'to': 'obsessed', 'way': 'up', 'score': 3}])
        self.assertEqual(text(server.INTERESTS), before)


class DialTests(Api):
    def test_an_accepted_suggestion_sets_one_dial_and_keeps_the_rest(self):
        surveyed()
        before = json.loads(text(server.INTERESTS))
        code, j = self.call('/api/interests/dial', {'id': 'romantasy', 'dial': 'obsessed', 'from': 'into it'})
        self.assertEqual(code, 200)
        after = json.loads(text(server.INTERESTS))
        self.assertEqual([i['dial'] for i in after['interests']], ['into it', 'obsessed', 'into it'])
        for k in ('never', 'picks', 'season_goal', 'surveyed'):
            self.assertEqual(after[k], before[k], k)
        self.assertEqual([i['dial'] for i in j['interests']], ['into it', 'obsessed', 'into it'])

    def test_a_bad_dial_or_interest_is_refused_and_nothing_is_written(self):
        surveyed()
        before = text(server.INTERESTS)
        for body in ({'id': 'romantasy', 'dial': 'very', 'from': 'into it'},
                     {'id': 'thriller', 'dial': 'obsessed', 'from': 'into it'},
                     {'dial': 'obsessed', 'from': 'into it'},
                     {'id': 'romantasy', 'dial': 'obsessed'},                    # no from
                     {'id': 'romantasy', 'dial': 'into it', 'from': 'curious'},   # she has it at into it now
                     ):
            code, j = self.call('/api/interests/dial', body)
            self.assertEqual(code, 400, body)
            self.assertTrue(j['error'])
        self.assertEqual(text(server.INTERESTS), before)

    def test_a_suggestion_turns_one_step_and_never_off(self):
        surveyed()
        code, _ = self.call('/api/interests/dial', {'id': 'romantasy', 'dial': 'curious', 'from': 'into it'})
        self.assertEqual(code, 200)
        before = text(server.INTERESTS)
        for body in ({'id': 'romantasy', 'dial': 'off', 'from': 'curious'},
                     {'id': 'romantasy', 'dial': 'obsessed', 'from': 'curious'}):
            code, j = self.call('/api/interests/dial', body)
            self.assertEqual(code, 400, body)
        self.assertEqual(text(server.INTERESTS), before)


if __name__ == '__main__':
    unittest.main()
