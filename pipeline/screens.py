"""The deterministic screens the reader's rules make: her never list, which
holds for every interest, and the romance rules (M/F only, no cowboys), which
hold for romance interests. The run's filter and the first visit's tasting
flight both read them, so a flight never pours a book a run would drop."""
import re

# her rule: no cowboy/cowgirl/western characters, any variant (2026-09-22).
# A hard drop — like the M/F screen, this is deterministic; the model gets a
# HARD_RULES reminder in curate.py but is never the gate.
NO_COWBOY = ('cowboy', 'cowgirl', 'ranch', 'rodeo', 'wrangler', 'buckaroo',
             'cattleman', 'western')


def cowboy_screen(title, genre):
    """True = excluded: cowboy/cowgirl/western character romance (her rule)."""
    title, genre = (title or '').lower(), (genre or '').lower()
    return any(k in title for k in NO_COWBOY) or any(k in genre for k in NO_COWBOY)


# a never word can name a whole family: her "cowboys" (the book brew's
# never list) means every cowboy/western variant (issue #35), not just the
# exact word. A word with no known family matches by itself.
NEVER_FAMILIES = {'cowboys': NO_COWBOY, 'cowboy': NO_COWBOY, 'cowgirl': NO_COWBOY,
                  'western': NO_COWBOY, 'ranch': NO_COWBOY, 'rodeo': NO_COWBOY}


def never_words_screen(title, genre, words):
    """True = excluded by the never list — which applies to every interest."""
    title, genre = (title or '').lower(), (genre or '').lower()
    for w in words:
        fam = NEVER_FAMILIES.get(w)
        if fam is not None:
            if any(k in title for k in fam) or any(k in genre for k in fam):
                return True
        elif w and (w in title or w in genre):
            return True
    return False


NO_QUEER = ('mm romance', 'male/male', 'mlm', 'gay romance', 'ff romance', 'female/female',
            'wlw', 'queer', 'nonbinary', 'non-binary', 'enby', 'lgbt', 'lesbian', 'sapphic',
            'achillean', 'boys love', 'gay fiction', 'transgender', 'trans romance',
            'two-spirit')
# standalone pairing markers the substring list misses ("MM Hockey Romance",
# "M/M", "m x m") — a real run let three MM titles through on 2026-09-21, and
# a live pick slipped in via the genre string "LGBTQIA+ Romance Books Romance"
# (2026-09-22) because no marker covered the LGBTQ spellings. Word boundaries
# keep "ff" out of "Office" and "gay" out of "Gaylord".
NO_QUEER_WORDS = (r'\bmm\b', r'\bm/m\b', r'\bm\s*x\s*m\b', r'\bff\b', r'\bf/f\b',
                  r'\bmmf\b', r'\bmfm\b', r'\bffm\b', r'\bgay\b', r'\bgl\b')


def queer_screen(title, genre):
    """True = excluded by the M/F-only rule (substring list + word markers).
    Lowercases itself — the call site does too, but the screen must not depend
    on that (a direct call with an Apple genre string like 'LGBTQIA+ ...'
    missed the whole list once)."""
    title, genre = (title or '').lower(), (genre or '').lower()
    if any(k in genre for k in NO_QUEER): return True
    if any(k in title for k in NO_QUEER): return True
    return any(re.search(w, title, re.I) or re.search(w, genre, re.I) for w in NO_QUEER_WORDS)
