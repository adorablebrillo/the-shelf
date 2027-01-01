#!/usr/bin/env python3
"""The Shelf — container server.
Serves the built page, holds settings (OpenRouter key, model), schedules the
monthly run (1st, 09:00), exposes a small JSON API used by the in-page
Settings pane. Pure stdlib — no pip installs."""
import json, os, re, shutil, glob, sys, subprocess, tempfile, threading, time, urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs, urlencode

BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)))
# repo root: /app in the image; the checkout root locally (container/ holds the
# server + symlinks there). data/ + seed-reads.json + pipeline/ hang off it.
REPO = BASE if os.path.isdir(os.path.join(BASE, 'data')) else os.path.dirname(BASE)
PIPELINE = os.path.join(BASE, 'pipeline')
CONFIG_DIR = os.environ.get('CFG_DIR') or (
    '/config' if (os.path.isdir('/config') and os.access('/config', os.W_OK)) else os.path.join(BASE, 'config'))
DIST = os.path.join(BASE, 'dist')
PORT = int(os.environ.get('PORT', 8787))
SETTINGS = os.path.join(CONFIG_DIR, 'settings.json')
# the reader's own shelves: every verdict, keyed by book identity. Lives beside
# settings so the mounted volume keeps it across redeploys.
STATE = os.path.join(CONFIG_DIR, 'reader-state.json')
# the author watch list the Authors tab (ticket #8) writes; fetch.py reads it
# every run (missing file is fine — nothing watched yet)
AUTHORS = os.path.join(CONFIG_DIR, 'authors.json')
# books she adds herself by search (ticket #84): the "add a book" panel on My
# Shelf and the Archive writes here; build.py ships them as `added`
ADDED = os.path.join(CONFIG_DIR, 'added-books.json')
# the book brew (THS-37): the reader's interests — the interests, the never
# list, her picks and her season goal. The run reads it; the survey and the
# Settings tab write it. One file, both front doors.
INTERESTS = os.path.join(CONFIG_DIR, 'interests.json')
LOGSD = os.path.join(CONFIG_DIR, 'logs')

# ---- personal data lives on the VOLUME -----------------------------------
# The repo ships blank defaults; a real shelf keeps its reader data in /config:
# library.json, sequels.json, seed-reads.json, taste-prompt.md. The pipeline
# resolves /config first (pipeline/paths.py); on the first boot of an install
# whose image still carries real data, ensure_personal_data() copies it in
# once. A blank image (fresh install) seeds nothing.
PERSONAL_SEEDS = [
    ('library.json', os.path.join('data', 'library.json'), 'series'),
    ('sequels.json', os.path.join('data', 'sequels.json'), 'series'),
    ('seed-reads.json', 'seed-reads.json', 'books'),
    ('taste-prompt.md', os.path.join('pipeline', 'taste-prompt.md'), 'text'),
]
GENERIC_TASTE_MARKER = 'generic default'


def _personal_meaningful(src, kind):
    """True when a seed source carries real data (never copies blanks)."""
    if not os.path.isfile(src):
        return False
    try:
        if kind == 'text':
            txt = open(src, encoding='utf-8', errors='replace').read()
            return len(txt) > 400 and GENERIC_TASTE_MARKER not in txt
        d = json.load(open(src))
        return bool(isinstance(d, dict) and d.get(kind))
    except Exception:
        return False


def ensure_personal_data():
    """Copy image -> volume once, never overwriting what is already there."""
    seeded, missing = [], []
    for name, rel, kind in PERSONAL_SEEDS:
        dst = os.path.join(CONFIG_DIR, name)
        if os.path.exists(dst):
            continue
        src = os.path.join(REPO, rel)
        if _personal_meaningful(src, kind):
            try:
                shutil.copy2(src, dst)
                seeded.append(name)
            except Exception as e:
                log('personal seed %s failed: %s' % (name, str(e)[:80]))
        else:
            missing.append(name)
    if seeded:
        log('personal data seeded into /config: ' + ', '.join(seeded))
    if 'library.json' in missing:
        log('note: no reader library yet — series lanes stay empty until /config/library.json exists (README: Bring your own data)')


def data_origins():
    """Where each personal file resolved from — the redeploy sanity check."""
    out = {}
    for name, rel, kind in PERSONAL_SEEDS:
        if os.path.exists(os.path.join(CONFIG_DIR, name)):
            out[name] = 'config'
        else:
            src = os.path.join(REPO, rel)
            out[name] = ('image' if _personal_meaningful(src, kind) else ('blank' if os.path.exists(src) else 'missing'))
    out['months'] = len(glob.glob(os.path.join(PIPELINE, 'data', 'month-*.json')))
    return out


def seed_baselines():
    """Bake-time baseline months -> the volume (same rule as run_pipeline's re-seed)."""
    try:
        for mf in glob.glob(os.path.join(PIPELINE, 'baseline', 'month-*.json')):
            dst = os.path.join(PIPELINE, 'data', os.path.basename(mf))
            if not os.path.exists(dst):
                shutil.copy2(mf, dst)
                log('baseline seeded: %s' % os.path.basename(mf))
    except Exception as e:
        log('baseline seed: %s' % str(e)[:80])

DEFAULTS = {
    'api_key': '', 'model': 'openai/gpt-4o-mini',
    'schedule': '0 9 1 * *', 'last_run': None, 'last_result': '', 'last_books': 0,
    'running': False,
}

# recommendations list: (model id, why, tier)
RECS = [
    ('openai/gpt-4o-mini', 'balanced pick — fast, clean JSON, cheap', 'recommended'),
    ('deepseek/deepseek-chat', 'cheapest good quality — cost-effective', 'cost'),
    ('google/gemini-2.5-flash', 'very fast, great value', 'cost'),
    ('anthropic/claude-3.5-haiku', 'best instruction-following for JSON curation', 'quality'),
    ('openrouter/auto', 'OpenRouter auto-routes to smartest value', 'balanced'),
]

def load_settings():
    try:
        s = json.load(open(SETTINGS))
    except Exception:
        s = {}
    return {**DEFAULTS, **s}

def _atomic_json(path, d, indent=None):
    """Write JSON via a UNIQUE temp file + rename: two concurrent writers can
    never share a temp (the #57 fold — a verdict fires two posts at once)."""
    os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or '.', prefix='.tmp-')
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(d, f, indent=indent)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save_settings(s):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    _atomic_json(SETTINGS, s, indent=1)

def log(msg, level='run'):
    os.makedirs(LOGSD, exist_ok=True)
    line = '%s [%s] %s' % (datetime.now().isoformat(), level, msg)
    print(line, flush=True)
    with open(os.path.join(LOGSD, 'monthly.log'), 'a') as f:
        f.write(line + '\n')

def api_key():
    return load_settings().get('api_key', '')

def fetch_models():
    """OpenRouter public model list; filter to the curated shortlist + live
    pricing. Falls back to a cached list when unreachable."""
    try:
        req = urllib.request.Request('https://openrouter.ai/api/v1/models',
                                     headers={'User-Agent': 'the-shelf/1.0'})
        d = json.loads(urllib.request.urlopen(req, timeout=25).read().decode())
        by_id = {m.get('id'): m for m in d.get('data', [])}
    except Exception as e:
        log('models fetch failed: %s' % str(e)[:80])
        by_id = {}
    out = []
    for mid, why, tier in RECS:
        m = by_id.get(mid) or {}
        p = m.get('pricing') or {}
        p_in = float(p.get('prompt', 0)) * 1e6
        p_out = float(p.get('completion', 0)) * 1e6
        out.append({
            'id': mid, 'name': m.get('name', mid), 'tier': tier, 'why': why,
            'in_mtok': round(p_in, 3), 'out_mtok': round(p_out, 3),
            'ctx': m.get('context_length', None),
        })
    if not out:
        raise RuntimeError('no models')
    return out

# one stage's time limit: a stage past it is stopped and the run ends as failed
STAGE_TIMEOUT = 1500

# one pipeline run at a time in this process. The lock, not the 'running' flag
# in settings.json, decides whether a run may start: the flag is only what the
# Settings pane shows, and a restart can leave it behind.
RUN_LOCK = threading.Lock()


def start_run(mode, settings=None):
    """Start a pipeline run in the background. False when one is already going."""
    if not RUN_LOCK.acquire(blocking=False):
        return False
    s = settings if settings is not None else load_settings()

    def go():
        try:
            run_pipeline(s, mode)
        finally:
            RUN_LOCK.release()
    try:
        threading.Thread(target=go, daemon=True).start()
    except Exception:
        RUN_LOCK.release()
        raise
    return True


def clear_stale_run():
    """At boot no run is going yet, so a 'running' flag on disk is left over
    from a run a restart cut off. Clear it, and say so in the last result."""
    s = load_settings()
    if not s.get('running'):
        return False
    s['running'] = False
    s['last_result'] = 'stopped by a restart (see logs)'
    save_settings(s)
    log('boot: the last run was cut off by a restart — cleared its running flag')
    return True


def run_pipeline(settings, mode='adhoc'):
    """fetch → releases → reference → filter → curate → build. Uses the in-container pipeline dir.
    mode='adhoc'     — "curate now": rolling last-30-days window (manual button)
    mode='scheduled' — the 1st-of-month drop: the previous month's books"""
    settings['running'] = True
    settings['last_result'] = ''
    save_settings(settings)
    env = dict(os.environ, OPENROUTER_API_KEY=settings.get('api_key', ''), SHELF_MODE=mode)
    # seed any missing baseline months into the mounted data dir so the archive
    # (June/July) survives the volume shadowing the image's baked files
    try:
        import shutil as _sh, glob as _gl
        for mf in _gl.glob(os.path.join(PIPELINE, 'baseline', 'month-*.json')):
            dst = os.path.join(PIPELINE, 'data', os.path.basename(mf))
            if not os.path.exists(dst):
                _sh.copy2(mf, dst)
    except Exception as e:
        log('baseline seed: %s' % e)
    steps = ['fetch.py', 'releases.py', 'reference.py', 'filter.py', 'curate.py', 'build.py']
    code = 0
    # Whatever a stage does — fails, runs past its time limit, or raises — the
    # run still ends below and clears 'running'. A flag left on would block
    # curate now and the monthly run until someone edited settings.json.
    try:
        for s in steps:
            log('stage: %s (%s)' % (s, mode))
            # one page build at a time: a run started during the boot full build
            # waits for it here instead of writing the page beside it
            try:
                with (BUILD_LOCK if s == 'build.py' else nullcontext()):
                    r = subprocess.run(['python3', os.path.join(PIPELINE, s)], capture_output=True,
                                       text=True, env=env, timeout=STAGE_TIMEOUT, cwd=PIPELINE)
            except subprocess.TimeoutExpired:
                log('stage %s took longer than %d minutes — stopped it' % (s, STAGE_TIMEOUT // 60))
                code = 1
                break
            log((r.stdout or '')[-800:] + (r.stderr or '')[-400:])
            if r.returncode != 0:
                code = r.returncode
                break
    except Exception as e:
        log('run stopped: %s' % str(e)[:200])
        code = 1
    mon = datetime.now().strftime('%Y-%m')
    n = 0
    try:
        # count the newest VALID month the page actually shows: past months
        # always count; a current-month file only when an ad-hoc run wrote it
        files = sorted(glob.glob(os.path.join(PIPELINE, 'data', 'month-*.json')))
        for mf in reversed(files):
            ym = os.path.basename(mf)[len('month-'):-len('.json')]
            if not re.match(r'^\d{4}-\d{2}$', ym) or ym > mon:
                continue
            if ym == mon:
                try:
                    if json.load(open(mf)).get('mode') != 'adhoc':
                        continue
                except Exception:
                    continue
            n = len(json.load(open(mf)).get('books', []))
            break
    except Exception:
        pass
    s = load_settings()
    s['running'] = False
    s['last_run'] = datetime.now().isoformat()
    s['last_result'] = 'success' if code == 0 else 'failed (see logs)'
    s['last_books'] = n
    save_settings(s)
    log('pipeline done: %s (%d books)' % (s['last_result'], n))

# ---------- scheduler thread ----------
def scheduler_tick(now, warned=None):
    """One look at the clock: start the monthly run when it is due. Returns
    the month it already logged a missing key for, so the log says it once."""
    s = load_settings()
    if now.day == 1 and now.hour >= 9 and not RUN_LOCK.locked():
        month = now.strftime('%Y-%m')
        last = s.get('last_run') or ''
        if not last.startswith(month):
            if not s.get('api_key'):
                # keep looking: the run starts once the key is saved
                if warned != month:
                    log('monthly run due — no API key saved yet, add it in shelf settings')
                return month
            if start_run('scheduled', s):
                log('monthly run triggered')
    return warned


def scheduler():
    warned = None
    while True:
        try:
            warned = scheduler_tick(datetime.now(), warned)
        except Exception as e:
            log('scheduler err: %s' % str(e)[:100])
        time.sleep(60)

# ---------- HTTP ----------
class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        b = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    KINDS = {'.html': 'text/html; charset=utf-8', '.js': 'application/javascript; charset=utf-8',
             '.webmanifest': 'application/manifest+json; charset=utf-8',
             '.css': 'text/css; charset=utf-8', '.png': 'image/png', '.jpg': 'image/jpeg',
             '.jpeg': 'image/jpeg', '.svg': 'image/svg+xml', '.webp': 'image/webp',
             '.ico': 'image/x-icon', '.woff2': 'font/woff2', '.woff': 'font/woff'}

    def _static(self, path):
        path = path.lstrip('/') or 'index.html'
        if '..' in path:
            return self._json({'error': 'bad path'}, 400)
        ext = os.path.splitext(path)[1].lower()
        full = os.path.join(DIST, path)
        if ext not in self.KINDS or not os.path.isfile(full):
            # unknown route or missing file -> the page itself (single-page app)
            full = os.path.join(DIST, 'index.html')
            ext = '.html'
        try:
            data = open(full, 'rb').read()
        except Exception:
            return self._json({'error': 'no build yet'}, 404)
        self.send_response(200)
        self.send_header('Content-Type', self.KINDS[ext])
        self.send_header('Content-Length', str(len(data)))
        # The page and its data must never come from a stale cache: a redeploy
        # pairs a NEW app with the data file it shipped, and an old cached
        # shelf-data.js blanks the archive (no book identities in it). Cover art
        # and the vendored runtime are static enough to cache briefly.
        self.send_header('Cache-Control',
                         'no-store' if ext in ('.html', '.js') else 'public, max-age=3600')
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        u = urlparse(self.path)
        if u.path == '/api/state':
            self._json(load_state())
        elif u.path == '/api/authors':
            self._json({'authors': load_authors()['authors']})
        elif u.path == '/api/search':
            q = (parse_qs(u.query).get('q') or [''])[0]
            try:
                rows, gr_ok = search_all(q)
                self._json({'results': rows, 'goodreads': 'ok' if gr_ok else 'down'})
            except Exception as e:
                log('book search failed: %s' % str(e)[:80])
                self._json({'error': 'Apple Books did not answer — try again', 'results': []}, 502)
        elif u.path == '/api/books':
            self._json({'books': load_added()['books']})
        elif u.path == '/api/interests':
            try:
                out = interests_payload(load_interests())
            except ValueError as e:
                return self._json({'error': str(e)[:160]}, 500)
            # the first visit greets a new install only: a shelf that already
            # holds books keeps the survey alone
            out['first_visit'] = out['need_survey'] and not shelf_ids()
            self._json(out)
        elif u.path == '/api/flight':
            try:
                self._json(flight_books())
            except ValueError as e:
                self._json({'error': str(e)[:160], 'books': [], 'short': []}, 500)
            except Exception as e:
                log('tasting flight failed: %s' % str(e)[:80])
                self._json({'error': 'Apple Books did not answer — try again', 'books': [], 'short': []}, 502)
        elif u.path == '/api/status':
            s = load_settings()
            self._json({'key_set': bool(s.get('api_key')), 'model': s.get('model'),
                        'schedule': s.get('schedule'), 'last_run': s.get('last_run'),
                        'last_result': s.get('last_result'), 'last_books': s.get('last_books'),
                        'running': s.get('running'), 'cron': 'in-container scheduler',
                        'data': data_origins()})
        elif u.path == '/api/models':
            try:
                self._json({'models': fetch_models()})
            except Exception as e:
                self._json({'error': str(e)[:120]}, 500)
        elif u.path == '/api/logs':
            try:
                lines = open(os.path.join(LOGSD, 'monthly.log')).read()[-4000:]
                self._json({'log': lines})
            except Exception:
                self._json({'log': ''})
        else:
            self._static(u.path)

    def _body(self):
        try:
            return json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
        except Exception:
            return {}

    def do_POST(self):
        u = urlparse(self.path)
        body = self._body()
        if u.path == '/api/state':
            # one writer at a time: the merge is read-modify-write, and a
            # verdict now fires two posts (states + reading) at once, and a
            # check-in can post its reading day beside them
            dropped = 0
            stamps_in = body.get('stamps') if isinstance(body.get('stamps'), dict) else {}
            season_in = any(isinstance(k, str) and k.startswith('season:') for k in stamps_in)
            # a season stamp is checked against her goal under the goal's own
            # lock, so no goal save lands between the check and the write
            with (interests_locked() if season_in else nullcontext()), STATE_LOCK:
                cur = load_state()
                cur['states'] = merge_states(cur.get('states'), body.get('states') or {})
                # #57: the reading channel — its own map beside the marks, merged
                # by the same last-write-wins rule (a reading flag must never
                # enter 'states': the pipeline reads that as verdicts)
                if 'reading' in body:
                    cur['reading'] = merge_states(cur.get('reading'), body.get('reading') or {})
                # THS-43 (Home part 2): the reading-day channel — per book, the
                # days she tapped "I read today". Merged by UNION, so a day
                # logged on the phone and a day logged on the desktop both
                # survive. It never enters 'states': the pipeline reads that
                # as verdicts, and a reading day is not one.
                if 'days' in body:
                    cur['days'], dropped = merge_days(cur.get('days'), body.get('days'))
                # THS-43 (Home part 2): the stamps she keeps — a season's goal
                # reached, an issue decided, a series finished. A stamp is
                # pressed in once and never taken back, so it travels like a
                # mark: per key, newest write wins, and both devices' stamps
                # add up.
                if 'stamps' in body:
                    incoming, held = season_checked(cur.get('stamps'), body.get('stamps'),
                                                    body.get('season_goal'), cur['states'],
                                                    body.get('tz'), body.get('tz_name'))
                    cur['stamps'], sd = merge_stamps(cur.get('stamps'), incoming)
                    dropped += sd + held
                # The hold shelf: her next books in her own order, one list
                # written whole. The newer list wins, so a move made on the
                # phone reaches the desktop as the same order.
                if 'hold' in body:
                    cur['hold'] = merge_hold(cur.get('hold'), body.get('hold'))
                save_state(cur)
            live = [k for k, v in cur['states'].items() if isinstance(v, dict) and v.get('s')]
            gone = [k for k, v in cur['states'].items() if isinstance(v, dict) and v.get('s') is None]
            days = sum(len(v) for v in (cur.get('days') or {}).values() if isinstance(v, list))
            log('reader state: %d marked, %d cleared, %d reading days%s'
                % (len(live), len(gone), days,
                   (', %d not a date (dropped)' % dropped) if dropped else ''))
            self._json({'ok': True, 'v': 2, 'states': cur['states'],
                        'reading': cur.get('reading') or {}, 'days': cur.get('days') or {},
                        'stamps': cur.get('stamps') or {},
                        'hold': cur.get('hold') or empty_hold(),
                        'updated': cur['updated']})
        elif u.path == '/api/settings':
            s = load_settings()
            if body.get('api_key') is not None:
                s['api_key'] = str(body['api_key']).strip()
            if body.get('model'):
                s['model'] = str(body['model']).strip()
            save_settings(s)
            log('settings saved (key %s, model %s)' %
                ('set' if s['api_key'] else 'cleared', s['model']))
            self._json({'ok': True, 'key_set': bool(s['api_key']), 'model': s['model']})
        elif u.path == '/api/authors':
            lst, err = authors_add(body.get('name'), body.get('lane'))
            if err:
                return self._json({'error': err, 'authors': lst}, 400)
            log('author watch added: %s' % lst[-1]['name'])
            self._json({'ok': True, 'authors': lst})
        elif u.path == '/api/books':
            rec, err = added_add(body)
            if err:
                return self._json({'error': err}, 400)
            log('book added: %s' % rec['id'][:60])
            self._json({'ok': True, 'book': rec, 'books': load_added()['books']})
        elif u.path == '/api/interests/split':
            # the mix the reader's dials ask for, computed by the same rule the
            # run uses — the page never keeps its own copy of it
            draft = interests_from_body(body)
            self._json({'ok': True, 'split': interests_split(draft)})
        elif u.path == '/api/interests/season-goal':
            try:
                doc, err = interests_set_season_goal(body)
            except Exception as e:
                log('interests: could not save the season goal (%s)' % str(e)[:80])
                return self._json({'error': 'the shelf server could not save your season goal'}, 500)
            if err:
                return self._json({'error': err}, 400)
            log('season goal saved: %d book(s)' % doc['season_goal'])
            self._json({'ok': True, **interests_payload(doc)})
        elif u.path == '/api/flight/pour':
            try:
                self._json({'ok': True, 'suggest': _pipeline_import('flight').lean(
                    load_interests(), body.get('marks') if isinstance(body.get('marks'), list) else [])})
            except ValueError as e:
                self._json({'error': str(e)[:160]}, 500)
            except Exception as e:
                log('tasting flight: could not read the marks (%s)' % str(e)[:80])
                self._json({'error': 'the shelf server could not read those marks'}, 500)
        elif u.path == '/api/interests/dial':
            try:
                doc, err = interests_set_dial(body)
            except Exception as e:
                log('interests: could not save a dial (%s)' % str(e)[:80])
                return self._json({'error': 'the shelf server could not save that dial'}, 500)
            if err:
                return self._json({'error': err}, 400)
            log('dial saved from the tasting flight: %s' % str(body.get('id'))[:60])
            self._json({'ok': True, **interests_payload(doc)})
        elif u.path == '/api/interests':
            try:
                doc = interests_save(body)
            except ValueError as e:
                return self._json({'error': str(e)[:160]}, 500)
            except Exception as e:
                log('interests: could not save (%s)' % str(e)[:80])
                return self._json({'error': 'the shelf server could not save your interests'}, 500)
            log('interests saved: %d interest(s), %d pick(s) an issue, surveyed %s'
                % (len(doc['interests']), doc['picks'], doc['surveyed'] or 'no'))
            out = {'ok': True, **interests_payload(doc)}
            if body.get('start_run') is True:
                # the survey asks for new picks right away: the saved answers
                # are on disk, so the run reads them. The answers stay saved
                # whether or not a run can start.
                s = load_settings()
                if not s.get('api_key'):
                    out['run'] = 'no-key'
                elif start_run('adhoc', s):
                    out['run'] = 'started'
                    log('survey saved: new picks started right away')
                else:
                    out['run'] = 'busy'
            self._json(out)
        elif u.path == '/api/import/goodreads':
            text = body.get('text')
            if not isinstance(text, str) or not text.strip():
                return self._json({'error': 'Choose your Goodreads export file first.'}, 400)
            if len(text) > GR_MAX_BYTES:
                return self._json({'error': 'That file is too large for a Goodreads export.'}, 400)
            dry = body.get('dry') is not False
            res, err = import_goodreads(text, dry=dry, track=body.get('track'))
            if err:
                return self._json({'error': err}, 400)
            if not dry:
                log('goodreads import: %d books (%s), %d left out, %d already marked, %d series not tracked'
                    % (res['imported'], ', '.join('%d %s' % (n, k) for k, n in res['counts'].items()),
                       res['left_out'], res['already'], len(res['untracked'])))
            self._json({'ok': True, 'dry': dry, **res})
        elif u.path == '/api/run':
            s = load_settings()
            if not s.get('api_key'):
                return self._json({'error': 'add your OpenRouter key in Settings first'}, 400)
            if not start_run('adhoc', s):
                return self._json({'error': 'a run is already in progress'}, 409)
            self._json({'ok': True, 'started': True, 'mode': 'adhoc'})
        else:
            self._json({'error': 'not found'}, 404)

    def do_DELETE(self):
        u = urlparse(self.path)
        body = self._body()
        if u.path == '/api/authors':
            lst = authors_remove(body.get('name'))
            log('author watch removed: %s' % str(body.get('name'))[:60])
            self._json({'ok': True, 'authors': lst})
        elif u.path == '/api/books':
            lst = added_remove(body.get('id'))
            log('book removed: %s' % str(body.get('id'))[:60])
            self._json({'ok': True, 'books': lst})
        else:
            self._json({'error': 'not found'}, 404)

def load_state():
    """The reader's own shelf state.
    {v, states:{<book id>:{s,t}}, reading:{<book id>:{s,t}},
     days:{<book id>:[<YYYY-MM-DD>, ...]}, stamps:{<key>:{s,t}},
     hold:{ids:[<book id>, ...], t}, updated}

    Every channel answers, even on a state file written before it existed: a
    page reading its own days must never have to guess whether a missing key
    means none or an old file."""
    try:
        d = json.load(open(STATE))
        if isinstance(d.get('states'), dict):
            d.setdefault('reading', {})
            d.setdefault('days', {})
            d.setdefault('stamps', {})
            d['hold'] = merge_hold(empty_hold(), d.get('hold'))
            return d
    except Exception:
        pass
    return {'v': 2, 'states': {}, 'reading': {}, 'days': {}, 'stamps': {},
            'hold': empty_hold(), 'updated': ''}


def save_state(d):
    """Atomic write — a mark must never be lost to a half-written file."""
    d['v'] = 2
    d['updated'] = datetime.now().strftime('%Y-%m-%dT%H:%M:%S')
    _atomic_json(STATE, d)


STATE_LOCK = threading.Lock()


def merge_states(server_states, incoming):
    """Per-key merge keyed on each mark's own timestamp, so a mark made on the
    phone and a mark made on the desktop both survive. A null state is a
    tombstone: an un-mark that has to travel between devices too."""
    out = dict(server_states or {})
    for k, v in (incoming or {}).items():
        if isinstance(v, dict):
            vs, vt = v.get('s'), int(v.get('t') or 0)
        else:
            vs, vt = v, 0
        cur = out.get(k)
        cur_t = int((cur or {}).get('t') or 0) if isinstance(cur, dict) else 0
        if vt < cur_t:
            continue
        out[k] = {'s': vs, 't': vt}
    return out


DAY_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')


def merge_days(server_days, incoming):
    """THS-43 (Home part 2): reading days merge by UNION, not by last-write-wins.

    A reading day is a fact about a calendar day, not a state that can be
    re-written: the phone's days and the desktop's days add up and neither
    device can lose the other's. Dates are the reader's own local days
    (YYYY-MM-DD); a book keeps its days sorted and duplicate-free.
    (days, dropped) — a value that is not a well-formed date is counted and
    left out, never stored, so the file holds only real days.
    """
    out = {}
    dropped = 0
    for src in (server_days, incoming):
        if not isinstance(src, dict):
            continue
        for bid, dates in src.items():
            if not isinstance(bid, str) or not bid:
                dropped += len(dates) if isinstance(dates, list) else 1
                continue
            if not isinstance(dates, list):
                dropped += 1
                continue
            keep = out.setdefault(bid, [])
            for d in dates:
                if real_day(d):
                    if d not in keep:
                        keep.append(d)
                else:
                    dropped += 1
    for bid in out:
        out[bid].sort()
    return out, dropped


STAMP_KEY_RE = re.compile(r'^(?:season:[a-z]{4,9}:\d{4}|issue:\d{1,4}|series:[a-z0-9]{1,80})$')


def merge_stamps(server_stamps, incoming):
    """The kept stamps travel like marks — newest write wins per key — but only
    on keys that name a stamp: season:<key>:<year>, issue:<n>, series:<name>.
    Any other key is counted and left out, so the row can never be filled with
    something the page cannot draw. Returns (stamps, dropped).
    """
    keep, dropped = {}, 0
    for k, v in (incoming or {}).items() if isinstance(incoming, dict) else []:
        if isinstance(k, str) and STAMP_KEY_RE.match(k):
            keep[k] = v
        else:
            dropped += 1
    return merge_states(server_stamps, keep), dropped


HOLD_MAX = 5


def empty_hold():
    return {'ids': [], 't': 0}


def merge_hold(server_hold, incoming):
    """The hold shelf is one ordered list of up to five book ids, written
    whole: {ids: [...], t}. The list with the newer time wins as a whole, so
    the order she set on one device is the order the other device shows. A
    list that is not one is ignored; ids are kept once each, in order, and
    only the first five count. Two lists with the same time are settled by
    their ids, the same way on the page, so both devices keep one list
    whichever order they arrive in."""
    def clean(h):
        if not isinstance(h, dict) or not isinstance(h.get('ids'), list):
            return None
        ids = []
        for i in h['ids']:
            if isinstance(i, str) and i and i not in ids:
                ids.append(i)
        try:
            t = int(h.get('t') or 0)
        except (TypeError, ValueError):
            t = 0
        return {'ids': ids[:HOLD_MAX], 't': t}
    cur = clean(server_hold) or empty_hold()
    new = clean(incoming)
    if new is None or (new['t'], '\n'.join(new['ids'])) < (cur['t'], '\n'.join(cur['ids'])):
        return cur
    return new


def real_day(d):
    """A reading day is one of the reader's own calendar days: YYYY-MM-DD and a
    date that exists. Anything else is not a day and is never stored."""
    if not isinstance(d, str) or not DAY_RE.match(d):
        return False
    try:
        datetime.strptime(d, '%Y-%m-%d')
        return True
    except ValueError:
        return False


def norm_author(name):
    """The fetch's normalization (fetch.py normkey — keep the two in step):
    lowercase, non-alphanumerics dropped."""
    return re.sub(r'[^a-z0-9]', '', str(name or '').lower())


def load_authors():
    """The watch list — only the authors she added. {v, authors:[{name,lane}]}."""
    try:
        d = json.load(open(AUTHORS))
        if isinstance(d.get('authors'), list):
            return d
    except Exception:
        pass
    return {'authors': []}


def save_authors(d):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    _atomic_json(AUTHORS, d, indent=1)


def authors_add(name, lane):
    """(authors, error). A duplicate answers 'author already on the list'."""
    name = ' '.join(str(name or '').split())
    if not name:
        return load_authors()['authors'], 'give the author a name'
    d = load_authors()
    key = norm_author(name)
    if any(norm_author(a.get('name')) == key for a in d['authors']):
        return d['authors'], 'author already on the list'
    lane = str(lane or '').strip() or None
    d['authors'].append({'name': name, 'lane': lane})
    save_authors(d)
    return d['authors'], None


def authors_remove(name):
    d = load_authors()
    key = norm_author(name)
    keep = [a for a in d['authors'] if norm_author(a.get('name')) != key]
    if len(keep) != len(d['authors']):
        d['authors'] = keep
        save_authors(d)
    return d['authors']


# Only one page build writes dist at a time (the boot full build, a run's build).
BUILD_LOCK = threading.Lock()


def run_build(offline=False, timeout=300):
    """pipeline/build.py once. offline=True is the quick boot build: saved
    data only (SHELF_OFFLINE=1 — cached covers and synopses, no network)."""
    env = dict(os.environ)
    env.pop('SHELF_OFFLINE', None)
    if offline:
        env['SHELF_OFFLINE'] = '1'
    return subprocess.run([sys.executable, os.path.join(PIPELINE, 'build.py')], env=env,
                          capture_output=True, text=True, timeout=timeout, cwd=PIPELINE)


# ---------- added books (ticket #84) ----------
# A book the runs never picked, found by an Apple Books search. One record per
# book identity (book_key, the id every mark keys on), so the reader's verdict
# on it travels through /api/state like any other mark.
ADDED_LOCK = threading.Lock()
UA = {'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125 Safari/537.36'}


def _pipeline_import(name):
    """A pipeline module (bookids, fetch) — /app/pipeline in the image, the
    repo's pipeline/ in a checkout."""
    for d in (PIPELINE, os.path.join(REPO, 'pipeline')):
        if os.path.isdir(d) and d not in sys.path:
            sys.path.insert(0, d)
    return __import__(name)


def apple_country():
    try:
        cfg = json.load(open(os.path.join(os.path.dirname(_pipeline_import('bookids').__file__), 'config.json')))
        return str(cfg.get('apple_country') or 'us')
    except Exception:
        return 'us'


def _get_text(url, timeout=20):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode('utf-8', 'replace')


def _clean(v, n=200):
    return ' '.join(str(v or '').split())[:n]


def _apple_rows(q, get_text):
    """Up to 10 Apple Books ebook results for a free-text query."""
    url = 'https://itunes.apple.com/search?' + urlencode(
        {'term': q, 'media': 'ebook', 'entity': 'ebook', 'limit': 10, 'country': apple_country()})
    book_key = _pipeline_import('bookids').book_key
    out, seen = [], set()
    for it in (json.loads(get_text(url)) or {}).get('results') or []:
        title, author = _clean(it.get('trackName')), _clean(it.get('artistName'))
        bid = book_key(title, author)
        if not title or not author or not bid or bid in seen:
            continue   # Apple lists some books twice (two editions): one row each
        seen.add(bid)
        art = it.get('artworkUrl100') or it.get('artworkUrl60') or ''
        out.append({'id': bid, 'title': title, 'author': author,
                    'date': str(it.get('releaseDate') or '')[:10],
                    'cover': art.replace('100x100bb', '600x600bb').replace('60x60bb', '600x600bb'),
                    'genre': ' '.join((it.get('genres') or [])[:3]),
                    'appleId': str(it.get('trackId') or ''),
                    'url': str(it.get('trackViewUrl') or '').split('?')[0]})
    return out[:10]


# Kindle-only books are not in Apple Books, so every search also asks
# Goodreads and lists the books Apple lacks after Apple's own rows. Apple's
# search is fuzzy and never answers empty (a title it lacks returns older
# books with similar words), so "Apple has no match" cannot be the trigger.
GOODREADS_ROWS = 5


class GoodreadsDown(Exception):
    """Goodreads gave no usable answer: its bot challenge, a failed request or
    a page whose markup the parser does not know. Never a real no-match."""


def _goodreads_get(url):
    return _pipeline_import('reference')._get(url, timeout=15)


def goodreads_rows(q, get_page=_goodreads_get):
    """Up to GOODREADS_ROWS Goodreads search rows shaped like Apple's rows
    (cover and date stay empty: Goodreads' search leaves them out, and the
    add reads the book's own page once). Raises GoodreadsDown when it cannot
    say; a real search with no result is []."""
    syn = _pipeline_import('synopses')
    book_key = _pipeline_import('bookids').book_key
    try:
        html = get_page(syn.search_url(q, ''))
    except Exception as e:
        raise GoodreadsDown(str(e)[:80])
    if syn._suspect(html):
        raise GoodreadsDown('bot challenge')
    rows = syn.parse_search(html)
    if rows is None:
        if syn._looks_like_search(html):
            return []
        raise GoodreadsDown('unknown page')
    out, seen = [], set()
    series = {}   # book id -> (series, number) from any of its editions' rows
    for r in rows:
        bid = book_key(_clean(r.get('title')), _clean(r.get('author')))
        if bid and r.get('series') and bid not in series:
            series[bid] = (r['series'], r.get('series_num') or '')
    for r in rows:
        title, author = _clean(r.get('title')), _clean(r.get('author'))
        gid = syn.gr_id(r.get('url'))
        bid = book_key(title, author)
        if not (title and author and gid and bid) or bid in seen:
            continue
        # Goodreads lists study guides, box sets, scanned-page stubs without a
        # writer and "<title> by <author>" duplicates beside the real book
        if syn._junk_title(title) or author.lower() == 'unknown author' \
                or (' by ' + author).lower() in title.lower():
            continue
        # a placeholder edition shows a stub blurb ('1'): the real edition is
        # the next row for that book
        if r.get('description') is not None and not syn._usable(r['description']):
            continue
        seen.add(bid)
        out.append({'id': bid, 'title': title, 'author': author, 'date': '', 'cover': '',
                    'genre': '', 'appleId': '', 'url': '', 'source': 'goodreads', 'gr': gid,
                    'series': series.get(bid, ('', ''))[0], 'series_num': series.get(bid, ('', ''))[1]})
        if len(out) == GOODREADS_ROWS:
            break
    return out


def _squash(s):
    return re.sub(r'[^a-z0-9]', '', str(s or '').lower())


def search_all(q, get_text=_get_text, get_page=_goodreads_get):
    """(rows, goodreads_ok). Apple's rows, then Goodreads' books that Apple
    did not list; a row whose title is the typed title comes first. The two
    searches run side by side. One failing leaves the other's rows; both
    failing raises Apple's error."""
    q = _clean(q, 120)
    if not q:
        return [], True
    with ThreadPoolExecutor(2) as pool:
        fa = pool.submit(_apple_rows, q, get_text)
        fg = pool.submit(goodreads_rows, q, get_page)
        apple, apple_err = [], None
        try:
            apple = fa.result()
        except Exception as e:
            apple_err = e
        gr, gr_ok = [], True
        try:
            gr = fg.result()
        except GoodreadsDown as e:
            log('goodreads search failed: %s' % e)
            gr_ok = False
    if apple_err and not gr:
        raise apple_err
    have = {r['id'] for r in apple}
    rows = apple + [r for r in gr if r['id'] not in have]
    want = _squash(q)
    rows.sort(key=lambda r: _squash(r['title']) != want)   # stable: only exact titles move up
    return rows, gr_ok


def search_books(q, get_text=_get_text, get_page=_goodreads_get):
    return search_all(q, get_text, get_page)[0]


def _interest_name(raw):
    """The run's name for an interest given as its id or its label; '' when
    the tab sent none. Unknown ids stay lowercased, so a run that reads the
    interests file after a later rename still finds a filing that matches."""
    raw = _clean(raw, 80)
    if not raw:
        return ''
    low = raw.lower()
    try:
        ints_mod = _interests()
        for i in (load_interests().get('interests') or []):
            if str(i.get('id') or '').lower() == low or str(i.get('label') or '').lower() == low:
                return ints_mod.name(i)
    except Exception:
        pass
    return low


def load_added():
    """{v, books:[{id,title,author,date,img,genre,appleId,url,series,series_num,added}]}"""
    try:
        d = json.load(open(ADDED))
        if isinstance(d.get('books'), list):
            return d
    except Exception:
        pass
    return {'v': 1, 'books': []}


def save_added(d):
    d['v'] = 1
    _atomic_json(ADDED, d, indent=1)


def added_add(book, get_text=_get_text, get_page=_goodreads_get):
    """(record, error). Saves one searched book; adding it twice returns the
    first record. Its Apple page (or, for a Goodreads row, its Goodreads page)
    is read once, outside the lock, for series, date and cover."""
    book = book if isinstance(book, dict) else {}
    title, author = _clean(book.get('title')), _clean(book.get('author'))
    bid = _pipeline_import('bookids').book_key(title, author)
    if not title or not author or not bid:
        return None, 'a book needs a title and an author'
    interest = _interest_name(book.get('interest'))
    same = [b for b in load_added()['books'] if b.get('id') == bid]
    if same:
        rec = same[0]
        # a book she added before the tab existed carries no interest: the
        # tab's "+ add" files it now. One already filed under another
        # interest stays there — one interest per book.
        if interest and not rec.get('interest'):
            with ADDED_LOCK:
                d = load_added()
                for b in d['books']:
                    if b.get('id') == bid:
                        b['interest'] = interest
                        rec = b
                save_added(d)
        if book.get('reading'):
            _mark_reading(rec['id'])
        return rec, None
    gid = re.sub(r'\D', '', str(book.get('gr') or ''))[:20]
    url = str(book.get('url') or '').split('?')[0]
    if not re.match(r'^https://books\.apple\.com/', url):
        url = ''   # only Apple's own book pages are ever fetched
    ser = {'series': '', 'num': ''}
    date, cover, genre = _clean(book.get('date'), 10), str(book.get('cover') or ''), _clean(book.get('genre'), 80)
    if gid and not url:
        # a Goodreads row (Apple Books has no such book): the search shows
        # no cover or date, so the book's own page is read once for them. A
        # page that cannot be read leaves them blank; the build finds a cover.
        ser = {'series': _clean(book.get('series'), 120),
               'num': _clean(book.get('series_num'), 8) if re.match(r'^\d{1,3}$', str(book.get('series_num') or '')) else ''}
        try:
            ref, syn = _pipeline_import('reference'), _pipeline_import('synopses')
            page_url = syn.gr_url(gid)
            html = get_page(page_url)
            found = None if syn._suspect(html) else ref.parse_book(html, page_url)
            if found:
                date = date or str(found.get('date') or '')
                cover = cover or str(found.get('cover') or '')
                genre = genre or _clean(' '.join((found.get('genres') or [])[:3]), 80)
        except Exception as e:
            log('added book goodreads lookup failed: %s' % str(e)[:80])
    elif url:
        try:
            ser = _pipeline_import('fetch').page_series(get_text(url))
        except Exception as e:
            log('added book series lookup failed: %s' % str(e)[:80])
    rec = {'id': bid, 'title': title, 'author': author,
           'date': date, 'img': cover if cover.startswith('https://') else '',
           'genre': genre, 'appleId': _clean(book.get('appleId'), 20),
           'url': url, 'series': _clean(ser.get('series'), 120), 'series_num': _clean(ser.get('num'), 8),
           'added': datetime.now().strftime('%Y-%m-%d')}
    if gid and not url:
        rec['gr'] = gid
    if interest:
        rec['interest'] = interest
    with ADDED_LOCK:
        d = load_added()
        same = [b for b in d['books'] if b.get('id') == bid]
        if same:
            return same[0], None
        d['books'].append(rec)
        save_added(d)
    if book.get('reading'):
        _mark_reading(rec['id'])
    return rec, None


def _mark_reading(bid):
    """The tab adds a book she is reading now: reading now is want plus a
    reading flag (#57), so both channels carry it — want files it on My
    Shelf, the flag gives it the first spot with a star."""
    now = int(time.time() * 1000)
    with STATE_LOCK:
        cur = load_state()
        cur['states'] = merge_states(cur.get('states'), {bid: {'s': 'want', 't': now}})
        cur['reading'] = merge_states(cur.get('reading'), {bid: {'s': True, 't': now}})
        save_state(cur)


def added_remove(bid):
    with ADDED_LOCK:
        d = load_added()
        keep = [b for b in d['books'] if b.get('id') != bid]
        if len(keep) != len(d['books']):
            d['books'] = keep
            save_added(d)
    return d['books']


# ---- the book brew: the interests file (THS-37) ----
# The run reads it; the survey and the Settings tab write it. The pipeline's
# interests module owns the file's shape (the defaults, the dial split, which
# interests the romance rules hold for) — the server only carries it.
DIALS = ('off', 'curious', 'into it', 'obsessed')
MODES = ('new', 'best ever', 'both')


def _interests():
    """The pipeline's interests module — one definition of the file."""
    return _pipeline_import('interests')


def load_interests():
    """The reader's interests: the volume file, or the defaults a blank
    install starts from. A corrupt file raises — the reader must never get
    silent default picks over her own list."""
    try:
        doc = json.load(open(INTERESTS))
    except FileNotFoundError:
        return _interests().defaults()
    except Exception as e:
        raise ValueError('interests.json unreadable: %s' % str(e)[:120])
    if not isinstance(doc, dict) or not isinstance(doc.get('interests'), list):
        raise ValueError('interests.json has no interests list')
    return doc


def save_interests(doc):
    """Write the interests file to the volume (atomic, like the other files).
    The search words already on the volume win: the reader's own save must
    not lose what the run found for an interest. One rule, from the pipeline's
    interests module, shared with the run's own save."""
    try:
        with open(INTERESTS) as f:
            cur = json.load(f)
    except Exception:
        cur = None
    if isinstance(cur, dict) and isinstance(cur.get('interests'), list):
        _interests().merge_terms(doc, cur)
    _atomic_json(INTERESTS, doc, indent=1)


def interests_split(doc):
    """The mix the reader's dials ask for: one row per active interest, in
    file order. The page reads it, so the survey's preview, the Settings tab
    and the run agree."""
    m = _interests()
    sp = m.split(doc)
    out = []
    for i in doc.get('interests') or []:
        if m.dial(i) == 'off':
            continue
        nm = m.name(i)
        out.append({'id': i.get('id') or '', 'label': i.get('label') or nm,
                    'n': int(sp.get(nm) or 0)})
    return out


def interests_payload(doc):
    """The book brew for the page: the interests, the never list, her
    picks, her season goal, the survey's shelves — and whether the survey is
    still owed (no surveyed day in the file)."""
    m = _interests()
    ints = []
    for i in doc.get('interests') or []:
        ints.append({'id': i.get('id') or '',
                     'label': i.get('label') or i.get('id') or '',
                     'kind': i.get('kind') or 'topic',
                     'dial': m.dial(i), 'mode': m.mode(i),
                     'romance': m.romance(i),
                     'reading': [{'title': r.get('title') or '', 'author': r.get('author') or ''}
                                 for r in (i.get('reading') or []) if isinstance(r, dict)]})
        b = m.birth(i)
        if b:
            ints[-1]['birth'] = '%04d-%02d' % b
            ints[-1]['months_old'] = m.months_old(i)
            ints[-1]['stage'] = m.stage(i)
    return {'v': 1,
            'name': m.display_name(doc.get('name')),
            'picks': int(doc.get('picks') or 12),
            'never': m.never(doc),
            'season_goal': doc.get('season_goal'),
            'surveyed': doc.get('surveyed') or None,
            'need_survey': not doc.get('surveyed'),
            'interests': ints,
            'catalog': m.catalog(),
            'split': interests_split(doc)}


# The survey, the book brew tab and Home's goal question all write
# interests.json, and so does the run (its search words); one lock makes each
# read-change-write whole, so no writer saves over a field another one just
# changed. The thread lock orders this server's writers; the file lock
# (pipeline interests.locked) orders them against the run's process.
INTERESTS_LOCK = threading.Lock()


@contextmanager
def interests_locked():
    with INTERESTS_LOCK, _interests().locked(INTERESTS):
        yield


def _zone(name):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name) if isinstance(name, str) and name else None
    except Exception:   # an unknown name, or no time zone database
        return None


def season_books(states, key, tz=None, tz_name=None):
    """The books she marked read or loved inside the season a stamp names
    (`season:<key>:<year>`, the year the season starts in): the count the
    page's ring fills on (app.html seasonBooks). A mark's day is her local
    day at the time of the mark: her time zone's own rules (`tz_name`, such
    as Europe/Madrid) when the server knows them, so a mark made before a
    clock change falls on the day her page shows; else the page's offset
    east of UTC in minutes (`tz`). A mark with no time is not counted."""
    m = re.match(r'^season:([a-z]+):(\d{4})$', key or '')
    if not m:
        return 0
    dates = _pipeline_import('season_dates').SEASON_DATES.get(m.group(1))
    if not dates:
        return 0
    (start, end), year = dates, int(m.group(2))
    off = tz if isinstance(tz, int) and not isinstance(tz, bool) and abs(tz) <= 14 * 60 else None
    zone = _zone(tz_name)
    n = 0
    for v in (states or {}).values():
        if not isinstance(v, dict) or v.get('s') not in ('read', 'loved'):
            continue
        try:
            t = float(v.get('t') or 0) / 1000
            day = (datetime.fromtimestamp(t, zone) if zone is not None
                   else datetime.utcfromtimestamp(t) + timedelta(minutes=off) if off is not None
                   else datetime.fromtimestamp(t)) if t else None
        except (TypeError, ValueError, OverflowError, OSError):
            day = None
        if not day:
            continue
        md = '%02d-%02d' % (day.month, day.day)
        if start <= end:
            n += start <= md <= end and day.year == year
        else:   # a season that wraps the new year began the year before
            n += (md >= start and day.year == year) or (md <= end and day.year == year + 1)
    return n


def season_checked(kept, incoming, goal, states=None, tz=None, tz_name=None):
    """A season stamp is kept for good, so a new one is accepted only with
    the goal the page checked it against, only when that goal is still the
    one she gave (the survey answered, the goal set), and only when the marks
    the server now holds still meet it — another device can have taken back a
    read since the page counted. The caller holds interests_locked(). Other
    stamps never wait on the goal: a post with no new season stamp reads
    nothing, and a goal that cannot be read holds back only the season
    stamps. Returns (stamps to merge, season stamps held back)."""
    if not isinstance(incoming, dict):
        return incoming, 0
    kept = kept if isinstance(kept, dict) else {}
    new = [k for k in incoming if isinstance(k, str) and k.startswith('season:')
           and not (kept.get(k) or {}).get('s')]
    if not new:
        return incoming, 0
    try:
        doc = load_interests()
        raw = doc.get('season_goal') if doc.get('surveyed') else None
        mine = None if raw is None or isinstance(raw, bool) else int(str(raw).strip())
    except Exception:   # unreadable, or not a number: no season stamp now
        mine = None
    ok = (mine is not None and 1 <= mine <= 365
          and isinstance(goal, int) and not isinstance(goal, bool) and goal == mine)
    out, held = {}, 0
    for k, v in incoming.items():
        if k in new and not (ok and season_books(states, k, tz, tz_name) >= mine):
            held += 1
            continue
        out[k] = v
    return out, held


def interests_save(body):
    """The reader's answers, written to the volume over the latest file: only
    the fields the page sends change. An interest keeps what the page does not
    send for it (a topic's birth, the run's search words) — a birth sent
    empty is cleared; the season goal
    changes only when the body names it (the survey does, the book brew tab
    does not); the survey stamps the day it was answered and another writer
    leaves the old date alone. Returns the saved doc."""
    body = body if isinstance(body, dict) else {}
    with interests_locked():
        cur = load_interests()
        ans = interests_from_body(body)
        old = {i.get('id'): i for i in (cur.get('interests') or []) if isinstance(i, dict)}
        for i in ans['interests']:
            for k, v in (old.get(i['id']) or {}).items():
                i.setdefault(k, v)
            # a birth sent empty is the switch turned off: it must not fall
            # back to the old file's month and year
            if i.get('birth') is None:
                i.pop('birth', None)
        doc = dict(cur)
        doc.update({'v': 1, 'name': ans['name'], 'picks': ans['picks'], 'never': ans['never'],
                    'interests': ans['interests']})
        if 'season_goal' in body:
            doc['season_goal'] = ans['season_goal']
        doc['surveyed'] = _clean(body.get('surveyed') or cur.get('surveyed') or '', 32) or None
        save_interests(doc)
    return doc


def interests_set_season_goal(body):
    """Home's own goal question: set only the season goal and keep every other
    field of the file as it is (a topic's birth, the run's search words, the
    surveyed day). Returns (doc, error); the goal is a whole number from 1 to
    365, the same bound the survey keeps."""
    raw = (body or {}).get('season_goal') if isinstance(body, dict) else None
    if isinstance(raw, bool) or not isinstance(raw, (int, str)):
        return None, 'Choose how many books this season.'
    try:
        n = int(str(raw).strip())
    except Exception:
        return None, 'Choose how many books this season.'
    if n < 1 or n > 365:
        return None, 'A season goal is from 1 to 365 books.'
    with interests_locked():
        doc = load_interests()
        doc['season_goal'] = n
        save_interests(doc)
    return doc, None


def interests_set_dial(body):
    """The tasting flight's accepted suggestion: turn one interest's dial one
    step from the dial the suggestion was made from (from), never below the
    flight's lowest, and keep every other field of the file as it is. A dial
    she changed elsewhere since is hers: the suggestion is refused, not
    applied over it. Returns (doc, error)."""
    fl = _pipeline_import('flight')
    body = body if isinstance(body, dict) else {}
    iid, dial, frm = body.get('id'), body.get('dial'), body.get('from')
    if not isinstance(iid, str) or not iid:
        return None, 'Name the interest to turn.'
    if dial not in DIALS or frm not in DIALS:
        return None, 'A dial is off, curious, into it or obsessed.'
    lo = DIALS.index(fl.LOWEST_SUGGESTED)
    if abs(DIALS.index(dial) - DIALS.index(frm)) != 1 or DIALS.index(dial) < lo:
        return None, 'A suggestion turns a dial one step, never off.'
    with interests_locked():
        doc = load_interests()
        hit = [i for i in doc.get('interests') or [] if isinstance(i, dict) and i.get('id') == iid]
        if not hit:
            return None, 'That interest is not in the book brew.'
        if _interests().dial(hit[0]) != frm:
            return None, 'That dial changed since the suggestion — it stays as you set it.'
        hit[0]['dial'] = dial
        save_interests(doc)
    return doc, None


def shelf_ids():
    """Every book on her shelf: the ones she marked and the ones she added."""
    ids = {k for k, v in (load_state().get('states') or {}).items()
           if isinstance(v, dict) and v.get('s')}
    ids.update(b.get('id') for b in load_added()['books'] if b.get('id'))
    return ids


def _apple_search(q, get_text, limit=50):
    """Apple Books' raw ebook results for one query."""
    url = 'https://itunes.apple.com/search?' + urlencode(
        {'term': q, 'media': 'ebook', 'entity': 'ebook', 'limit': limit, 'country': apple_country()})
    return (json.loads(get_text(url)) or {}).get('results') or []


def flight_books(get_text=_get_text):
    """The first visit's tasting flight (pipeline/flight.py owns its rules):
    each turned-up interest's first searches on Apple Books, poured from.
    A failed search leaves that interest short; every search failing raises."""
    fl = _pipeline_import('flight')
    doc = load_interests()
    plan = fl.shares(doc)
    jobs = [(i.get('id') or '', q) for i, _ in plan for q in fl.queries(i)]
    results, failed = {}, 0
    with ThreadPoolExecutor(4) as pool:
        futs = [(iid, pool.submit(_apple_search, q, get_text)) for iid, q in jobs]
        for iid, f in futs:
            try:
                results.setdefault(iid, []).extend(f.result())
            except Exception as e:
                failed += 1
                log('tasting flight: a search failed (%s)' % str(e)[:80])
    if jobs and failed == len(jobs):
        raise RuntimeError('every Apple Books search failed')
    out = fl.pour(doc, results, shelf_ids())
    log('tasting flight: %d book(s) poured%s' % (len(out['books']), ', %d interest(s) short' % len(out['short']) if out['short'] else ''))
    return out


def interests_from_body(body):
    """The reader's answers, checked and bounded: known fields only, nothing
    longer than the file can hold, every dial and mode one the run knows."""
    m = _interests()
    body = body if isinstance(body, dict) else {}
    name = _clean(body.get('name') or m.DEFAULT_NAME, 60) or m.DEFAULT_NAME
    try:
        picks = int(body.get('picks') or 12)
    except Exception:
        picks = 12
    picks = max(1, min(60, picks))
    never = []
    for w in (body.get('never') or [])[:30]:
        w = _clean(w, 60).lower()
        if w and w not in never:
            never.append(w)
    season = body.get('season_goal')
    if season is not None:
        try:
            season = int(season)
        except Exception:
            season = None
        if season is not None:
            season = max(1, min(365, season))
    ints = []
    for i in (body.get('interests') or [])[:40]:
        if not isinstance(i, dict):
            continue
        iid = _clean(i.get('id') or '', 60)
        label = _clean(i.get('label') or '', 60)
        if not iid or not label:
            continue
        kind = i.get('kind') if i.get('kind') in ('story', 'topic') else 'topic'
        dial = i.get('dial') if i.get('dial') in DIALS else 'into it'
        mode = i.get('mode') if i.get('mode') in MODES else ('new' if kind == 'story' else 'both')
        reading = []
        for r in (i.get('reading') or [])[:20]:
            if not isinstance(r, dict):
                continue
            t = _clean(r.get('title') or '', 120)
            a = _clean(r.get('author') or '', 120)
            if t:
                reading.append({'title': t, 'author': a})
        ints.append({'id': iid, 'label': label, 'kind': kind, 'dial': dial, 'mode': mode,
                     'romance': m.romance({'id': iid, 'label': label}),
                     'reading': reading})
        # birth: absent keeps the file's own; empty clears it; "YYYY-MM" on a
        # topic sets it. Anything else is not a month and year and is left
        # out, so a bad value cannot erase a good one.
        if kind == 'topic' and 'birth' in i:
            raw = i.get('birth')
            if raw in (None, ''):
                ints[-1]['birth'] = None
            else:
                b = m.birth({'birth': raw}) if re.match(r'^\d{4}-\d{2}$', str(raw)) else None
                if b:
                    ints[-1]['birth'] = '%04d-%02d' % b
    return {'name': name, 'picks': picks, 'never': never,
            'season_goal': season, 'interests': ints}


# ---------- Goodreads import (ticket #93) ----------
# The Settings Import tab sends the Goodreads export file (My Books → Import
# and export → Export Library). A dry call previews; the second call imports.
# Every imported book is an added book (added-books.json) with its mark in the
# reader state. No web lookups: covers and blurbs fill over later page builds.
GR_REQUIRED = ('Title', 'Author', 'Exclusive Shelf')
GR_DNF = ('dnf', 'didnotfinish')          # shelf names, letters and digits only
GR_MAX_BYTES = 20 * 1024 * 1024


def _gr_shelf(s):
    return re.sub(r'[^a-z0-9]', '', str(s or '').lower())


def gr_title(raw):
    """'Fourth Wing (The Empyrean, #1)' -> ('Fourth Wing', 'The Empyrean', '1').
    Goodreads writes the series and number in brackets at the end of a title."""
    raw = _clean(raw)
    m = re.search(r'\s*\(([^()]+?),?\s+#\s*(\d+(?:\.\d+)?)(?:\s*-\s*\d+(?:\.\d+)?)?\)\s*$', raw)
    if not m:
        return raw, '', ''
    return raw[:m.start()].strip() or raw, m.group(1).strip(), m.group(2)


def gr_time(*dates):
    """The mark's time in ms: the first date given (Date Read, then Date Added),
    at noon local time so the day never shifts. No date at all is 1 — the
    oldest possible mark, still newer than no mark."""
    for d in dates:
        m = re.match(r'\s*(\d{4})[/-](\d{1,2})[/-](\d{1,2})', str(d or ''))
        if m:
            try:
                return int(datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), 12).timestamp() * 1000)
            except (ValueError, OverflowError):
                continue
    return 1


def gr_verdict(exclusive, shelves, rating):
    """(verdict, reading now, why left out). The agreed mapping: read with 5
    stars is loved; read with fewer or no stars is read; to-read is want;
    currently-reading is want plus reading now; a dnf shelf is not for me;
    any other shelf is left out."""
    ex = _gr_shelf(exclusive)
    if ex in GR_DNF or any(_gr_shelf(s) in GR_DNF for s in shelves):
        return 'skip', False, ''
    if ex == 'read':
        return ('loved' if rating == 5 else 'read'), False, ''
    if ex == 'toread':
        return 'want', False, ''
    if ex == 'currentlyreading':
        return 'want', True, ''
    return None, False, 'on the shelf “%s”' % (_clean(exclusive, 60) or 'none')


def parse_goodreads(text):
    """-> (books, left_out, error). books: one dict per book in the file;
    left_out: [{title, author, why}]."""
    import csv, io
    book_key = _pipeline_import('bookids').book_key
    text = str(text or '').lstrip('﻿')
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames or any(c not in reader.fieldnames for c in GR_REQUIRED):
        return [], [], 'This is not a Goodreads export file: it has no Title, Author and Exclusive Shelf columns.'
    books, left, seen = [], [], set()
    for row in reader:
        title, series, num = gr_title(row.get('Title'))
        author = _clean(row.get('Author'))
        bid = book_key(title, author)
        if not title or not author or not bid:
            left.append({'title': title, 'author': author, 'why': 'no title or author'})
            continue
        if bid in seen:
            left.append({'title': title, 'author': author, 'why': 'listed twice'})
            continue
        try:
            rating = int(str(row.get('My Rating') or '0').strip() or 0)
        except ValueError:
            rating = 0
        shelves = [s for s in str(row.get('Bookshelves') or '').split(',') if s.strip()]
        verdict, reading, why = gr_verdict(row.get('Exclusive Shelf'), shelves, rating)
        if not verdict:
            left.append({'title': title, 'author': author, 'why': why})
            continue
        seen.add(bid)
        books.append({'id': bid, 'title': title, 'author': author, 'series': series,
                      'series_num': num, 'rating': rating, 's': verdict, 'reading': reading,
                      't': gr_time(row.get('Date Read'), row.get('Date Added')),
                      'isbn13': re.sub(r'[^0-9Xx]', '', str(row.get('ISBN13') or ''))[:13],
                      # the Goodreads Book Id: its own page is goodreads.com/book/show/<gr>
                      'gr': re.sub(r'[^0-9]', '', str(row.get('Book Id') or ''))[:20]})
    return books, left, None


def gr_series(books):
    """The series of the read and loved books, ticked first when she read 2 or
    more of its books or gave one 4 or 5 stars. Sorted ticked first, then by
    how many she read."""
    norm = _pipeline_import('sequels').norm_name
    groups = {}
    for b in books:
        if b['s'] not in ('read', 'loved') or not b['series']:
            continue
        key = norm(b['series'])
        if not key:
            continue
        g = groups.setdefault(key, {'name': b['series'], 'author': b['author'], 'read': 0, 'top': 0})
        g['read'] += 1
        g['top'] = max(g['top'], b['rating'])
    out = []
    for g in groups.values():
        out.append({'name': g['name'], 'author': g['author'], 'read': g['read'],
                    'ticked': g['read'] >= 2 or g['top'] >= 4})
    out.sort(key=lambda g: (not g['ticked'], -g['read'], g['name'].lower()))
    return out


def import_goodreads(text, dry=True, track=None):
    """The preview (dry) or the import itself. track: the series names she
    ticked; on an import, every other series found goes to the untracked list
    in added-books.json, which the series tracked from marks skip. A mark the
    app already holds — set or cleared — is never changed, so a second import
    of the same file adds nothing."""
    books, left, err = parse_goodreads(text)
    if err:
        return None, err
    states = load_state().get('states') or {}
    fresh = [b for b in books if b['id'] not in states]
    already = [b for b in books if b['id'] in states]
    series = gr_series(fresh)
    counts = {'loved': 0, 'read': 0, 'want': 0, 'skip': 0}
    for b in fresh:
        counts[b['s']] += 1
    why = {}
    for x in left:
        why[x['why']] = why.get(x['why'], 0) + 1
    out = {'counts': counts, 'reading': sum(1 for b in fresh if b['reading']),
           'total': len(fresh), 'left_out': len(left),
           'left_why': [{'why': k, 'n': n} for k, n in sorted(why.items(), key=lambda kv: -kv[1])],
           'already': len(already), 'series': series}
    if dry:
        return out, None

    norm = _pipeline_import('sequels').norm_name
    if track is None:
        track = [g['name'] for g in series if g['ticked']]
    ticked = {norm(n) for n in track if isinstance(n, str)}
    unticked = {norm(g['name']): g['name'] for g in series if norm(g['name']) not in ticked}
    try:
        verdicts = _pipeline_import('verdicts')   # every book the shelf already shows
        shown = verdicts.book_details(os.path.join(os.path.dirname(verdicts.__file__), 'data'))
    except Exception as e:
        log('goodreads import: book lookup failed (%s)' % str(e)[:80])
        shown = {}
    today = datetime.now().strftime('%Y-%m-%d')
    with ADDED_LOCK:
        d = load_added()
        have = {b.get('id') for b in d['books']}
        for b in fresh:
            if b['id'] in have or b['id'] in shown:
                continue   # a pick or a series volume already: the mark is enough
            d['books'].append({'id': b['id'], 'title': b['title'], 'author': b['author'],
                               'date': '', 'img': '', 'genre': '', 'appleId': '', 'url': '',
                               'series': b['series'], 'series_num': b['series_num'],
                               'isbn13': b['isbn13'], 'gr': b['gr'], 'added': today, 'from': 'goodreads'})
            have.add(b['id'])
        keep = [n for n in (d.get('untracked') or []) if isinstance(n, str) and norm(n) not in ticked]
        keep_keys = {norm(n) for n in keep}
        d['untracked'] = sorted(keep + [n for k, n in unticked.items() if k not in keep_keys], key=str.lower)
        save_added(d)
    with STATE_LOCK:
        cur = load_state()
        st = cur.get('states') or {}
        rd = cur.get('reading') or {}
        for b in fresh:
            if b['id'] in st:
                continue   # marked while the preview was open: the app's mark wins
            st[b['id']] = {'s': b['s'], 't': b['t']}
            if b['reading'] and b['id'] not in rd:
                rd[b['id']] = {'s': True, 't': b['t']}
        cur['states'], cur['reading'] = st, rd
        save_state(cur)
    out['imported'] = len(fresh)
    out['untracked'] = sorted(unticked.values(), key=str.lower)
    return out, None


def ensure_default(offline=False):
    """Never serve a blank page: rebuild from the volume's months at boot when
    any exist (a redeploy must never serve a stale baked page over live data),
    else fall back to the baked page or the design placeholder.
    offline=True is the quick build before the port opens; the full build
    (lookups for new covers and synopses) runs after it, in the background."""
    kind = 'quick' if offline else 'full'
    try:
        months = sorted(glob.glob(os.path.join(PIPELINE, 'data', 'month-*.json')))
        if months:
            r = run_build(offline, timeout=120 if offline else 300)
            if r.returncode == 0 and os.path.isfile(os.path.join(DIST, 'index.html')):
                log('boot: %s rebuild of the page from %d volume months' % (kind, len(months)))
                return
            log('boot: %s rebuild failed — keeping the page already there (%s)'
                % (kind, (r.stderr or r.stdout or '')[-160:]))
            # the writer may have targeted pipeline/dist instead (flattened layouts)
            bd = os.path.join(PIPELINE, 'dist', 'index.html')
            if os.path.isfile(bd):
                shutil.copy2(bd, os.path.join(DIST, 'index.html'))
                bm = os.path.join(PIPELINE, 'dist', 'manifest.webmanifest')
                if os.path.isfile(bm):  # ticket #12 — install metadata rides along
                    shutil.copy2(bm, os.path.join(DIST, 'manifest.webmanifest'))
                ba = os.path.join(PIPELINE, 'dist', 'assets')
                da = os.path.join(DIST, 'assets')
                if os.path.isdir(ba):
                    shutil.copytree(ba, da, dirs_exist_ok=True)
                log('boot: mirrored pipeline dist into served dist')
                return
        if os.path.isfile(os.path.join(DIST, 'index.html')):
            return
        # nothing baked and nothing on the volume: build the blank-state page
        r = run_build(offline, timeout=120 if offline else 300)
        if r.returncode == 0 and os.path.isfile(os.path.join(DIST, 'index.html')):
            log('boot: built the blank-state page')
            return
        log('boot: no page yet — press curate now in shelf settings, or wait for the 1st')
    except Exception as e:
        log('boot: %s default page error: %s' % (kind, e))


def full_build():
    """The boot full build, after the port is open: new covers and synopses."""
    with BUILD_LOCK:
        ensure_default(offline=False)


def boot(port=None, host='0.0.0.0'):
    """Quick build from saved data, open the port, then start the full build
    in the background. A restart serves the page in seconds instead of after
    every lookup (the full build alone can take minutes). Returns the bound
    server and the full build's thread."""
    os.makedirs(CONFIG_DIR, exist_ok=True)
    os.makedirs(LOGSD, exist_ok=True)
    if not os.path.isdir(DIST):
        os.makedirs(DIST, exist_ok=True)
    clear_stale_run()
    ensure_personal_data()
    seed_baselines()
    ensure_default(offline=True)
    srv = ThreadingHTTPServer((host, PORT if port is None else port), H)
    log('The Shelf server on %s:%d' % (host, srv.server_address[1]))
    full = threading.Thread(target=full_build, daemon=True)
    full.start()
    return srv, full


def main():
    srv, _ = boot()
    threading.Thread(target=scheduler, daemon=True).start()
    srv.serve_forever()

if __name__ == '__main__':
    main()
