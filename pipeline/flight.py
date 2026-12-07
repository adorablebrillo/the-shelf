#!/usr/bin/env python3
"""The tasting flight: the first visit's short pour of well-loved books.

After the survey, the first visit shows her a few books from the interests
she turned up, so her first marks narrow the brew before the first issue.
This module owns the flight's rules; the server only asks Apple Books and
carries the answer:

  · the flight holds FLIGHT_SIZE books (9: three per interest for a usual
    three-interest brew), shared evenly over the interests whose dial is on,
    the strongest dials first when the books do not divide evenly;
  · a flight book is rated MIN_RATING or more by MIN_COUNT readers or more
    (the run's own best-ever proof, config.json trad_pub_score_*), is not on
    her shelf yet, and passes the never list and, for a romance interest,
    the romance rules — the same screens the run's filter applies;
  · her marks on it are ordinary verdicts. A dial changes only when she
    accepts a suggestion, and a suggestion moves one dial by one step.
"""
import json
import os
import re

import interests
from bookids import book_key
from screens import never_words_screen, queer_screen
from synopses import _junk_title

BASE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(BASE, 'config.json')))

FLIGHT_SIZE = 9
MIN_RATING = CFG.get('trad_pub_score_rating', 4.0)
MIN_COUNT = CFG.get('trad_pub_score_count', 100)
QUERIES_PER_INTEREST = 2

# how much each verdict leans the interest it was poured for; "not sure"
# leaves no mark, so it never reaches here
LEAN = {'loved': 2, 'want': 1, 'read': 1, 'skip': -2}
# the lean that earns a suggestion: e.g. one loved and one want, or two not
# for me with nothing liked beside them
LEAN_UP = 3
LEAN_DOWN = -3
# a suggestion never turns an interest off: she picked it in the survey a
# minute earlier, and off (no picks at all) is hers to choose on the tab
LOWEST_SUGGESTED = 'curious'
# a flight tastes one book at a time: a boxed set or a "Books 1-3" bundle is
# several books under one cover, which the run's junk list does not name
BUNDLE = re.compile(r'\bboxed\s+set\b|\bbooks?\s+\d+\s*[-\u2013]\s*\d+\b', re.I)


def shares(doc, n=FLIGHT_SIZE):
    """[(interest, books)] for the interests whose dial is on, strongest dial
    first (file order breaks ties). Every interest gets n // k books; the
    strongest take the remainder one each. More interests than books: the
    n strongest get one each."""
    act = [i for i in interests.active(doc)]
    order = sorted(range(len(act)), key=lambda k: (-interests.weight(act[k]), k))
    act = [act[k] for k in order]
    if not act or n <= 0:
        return []
    if len(act) >= n:
        return [(i, 1) for i in act[:n]]
    each, left = divmod(n, len(act))
    return [(i, each + (1 if k < left else 0)) for k, i in enumerate(act)]


def queries(i):
    """The Apple Books searches for one interest: its first search words, or
    its label when the run has not found words for it yet (a typed interest
    before its first run)."""
    t = [w for w in interests.terms(i) if str(w).strip()]
    return t[:QUERIES_PER_INTEREST] or [str(i.get('label') or i.get('id') or '').strip()]


def from_apple(it):
    """One Apple Books search result -> the flight's book shape, or None."""
    title = ' '.join(str(it.get('trackName') or '').split())[:200]
    author = ' '.join(str(it.get('artistName') or '').split())[:200]
    bid = book_key(title, author)
    if not (title and author and bid):
        return None
    art = str(it.get('artworkUrl100') or it.get('artworkUrl60') or '')
    return {'id': bid, 'title': title, 'author': author,
            'date': str(it.get('releaseDate') or '')[:10],
            'cover': art.replace('100x100bb', '600x600bb').replace('60x60bb', '600x600bb'),
            'genre': ' '.join((it.get('genres') or [])[:3]),
            'appleId': str(it.get('trackId') or ''),
            'url': str(it.get('trackViewUrl') or '').split('?')[0],
            'rating': it.get('averageUserRating'),
            'rating_count': it.get('userRatingCount') or 0}


def pourable(b, i, doc, shelf):
    """True when book b may be poured for interest i."""
    r, rc = b.get('rating'), b.get('rating_count') or 0
    if not (isinstance(r, (int, float)) and not isinstance(r, bool) and r >= MIN_RATING):
        return False
    if not (isinstance(rc, int) and rc >= MIN_COUNT):
        return False
    if b['id'] in shelf or _junk_title(b['title']) or BUNDLE.search(b['title']):
        return False
    if never_words_screen(b['title'], b['genre'], interests.never(doc)):
        return False
    if interests.romance(i) and queer_screen(b['title'], b['genre']):
        return False
    return True


def pour(doc, results, shelf, n=FLIGHT_SIZE):
    """The flight. results: {interest id: [Apple search result, ...]} from
    that interest's queries; shelf: the ids of every book she has marked or
    added. Returns {'books': [...], 'short': [...]}: each book carries the
    interest it was poured for (id and label); 'short' names each interest
    that found fewer books than its share, so the page can say so."""
    out, short, taken = [], [], set()
    for i, k in shares(doc, n):
        iid = i.get('id') or ''
        cands = []
        for it in results.get(iid) or []:
            b = from_apple(it)
            if b and pourable(b, i, doc, shelf):
                cands.append(b)
        # the best-loved first: the most readers, then the higher rating
        cands.sort(key=lambda b: (-(b['rating_count'] or 0), -(b['rating'] or 0), b['id']))
        got, authors = [], set()
        for b in cands:
            if len(got) == k:
                break
            a = b['author'].lower()
            if b['id'] in taken or a in authors:
                continue   # one book an author, and never one book twice
            got.append(dict(b, interest=iid, label=i.get('label') or iid))
            taken.add(b['id'])
            authors.add(a)
        if len(got) < k:
            short.append({'id': iid, 'label': i.get('label') or iid, 'found': len(got), 'share': k})
        out.extend(got)
    return {'books': out, 'short': short}


def lean(doc, marks):
    """The dial suggestions after her marks. marks: [{'interest': id, 's':
    verdict}], one per marked flight book. Returns one suggestion per interest
    whose marks lean far enough: {'id', 'label', 'dial' (now), 'to', 'way'
    ('up' or 'down'), 'score'}. Nothing is saved here."""
    score = {}
    for m in marks or []:
        if not isinstance(m, dict):
            continue
        s = m.get('s')
        v = LEAN.get(s) if isinstance(s, str) else None
        if v is None:
            continue
        iid = str(m.get('interest') or '')
        score[iid] = score.get(iid, 0) + v
    out = []
    lo = interests.DIALS.index(LOWEST_SUGGESTED)
    for i in doc.get('interests') or []:
        iid = i.get('id') or ''
        s = score.get(iid)
        if s is None:
            continue
        cur = interests.dial(i)
        k = interests.DIALS.index(cur)
        if s >= LEAN_UP and k < len(interests.DIALS) - 1:
            to, way = interests.DIALS[k + 1], 'up'
        elif s <= LEAN_DOWN and k > lo:
            to, way = interests.DIALS[k - 1], 'down'
        else:
            continue
        out.append({'id': iid, 'label': i.get('label') or iid, 'dial': cur,
                    'to': to, 'way': way, 'score': s})
    return out
