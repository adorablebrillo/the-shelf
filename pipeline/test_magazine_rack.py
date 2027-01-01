#!/usr/bin/env python3
"""The rack receives every pick from each issue, including repeated and marked books."""
import json
import os
import unittest
import test_home_meter

HERE = test_home_meter.HERE


class RackBuildTests(unittest.TestCase):
    setUp = test_home_meter.MeterDataTests.setUp
    tearDown = test_home_meter.MeterDataTests.tearDown
    _build = test_home_meter.MeterDataTests._build
    def test_issue_lists_keep_repeated_and_resolved_picks(self):
        data_dir = os.path.join(self.pipe, 'data')
        repeated = {'id': 'old', 'title': 'A made up book', 'author': 'An author', 'genre': 'romantasy'}
        for ym, books in [('2020-01', [repeated]), ('2020-02', [repeated])]:
            with open(os.path.join(data_dir, 'month-%s.json' % ym), 'w') as f:
                json.dump({'books': books, 'top_pick': 'old'}, f)
        with open(os.path.join(self.cfg, 'reader-state.json'), 'w') as f:
            json.dump({'states': {'amadeupbook--anauthor': {'s': 'loved', 't': 1}}}, f)
        issues = self._build()['issues']
        self.assertEqual([x['ym'] for x in issues], ['2020-01', '2020-02', self.ym])
        self.assertEqual([x['books'][0]['title'] for x in issues[:2]], ['A made up book'] * 2)
        self.assertTrue(issues[0]['books'][0]['top'])


class SeenCoverTests(unittest.TestCase):
    def test_merge_keeps_both_devices_and_rejects_bad_values(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('shelf_server', os.path.join(HERE, '..', 'container', 'server.py'))
        server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(server)
        self.assertEqual(server.merge_seen_covers(['2020-01'], ['2020-02', 'bad', '2020-01']),
                         ['2020-01', '2020-02'])

    def test_seen_cover_union_all_two_device_subsets(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('shelf_server', os.path.join(HERE, '..', 'container', 'server.py'))
        server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(server)
        issues = ['2020-01', '2020-02', '2020-03']
        subsets = [[issue for i, issue in enumerate(issues) if bits & (1 << i)]
                   for bits in range(8)]
        for left in subsets:
            for right in subsets:
                expected = sorted(set(left) | set(right))
                self.assertEqual(server.merge_seen_covers(left, right), expected)
                self.assertEqual(server.merge_seen_covers(right, left), expected)

    def test_seen_cover_survives_reload_and_later_claims(self):
        import importlib.util
        import tempfile
        spec = importlib.util.spec_from_file_location('shelf_server', os.path.join(HERE, '..', 'container', 'server.py'))
        server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(server)
        with tempfile.TemporaryDirectory() as folder:
            server.STATE = os.path.join(folder, 'reader-state.json')
            self.assertTrue(server.claim_cover('2020-01'))
            self.assertFalse(server.claim_cover('2020-01'))
            self.assertTrue(server.claim_cover('2020-02'))
            self.assertEqual(server.load_state()['seen_covers'], ['2020-01', '2020-02'])

    def test_only_one_device_claims_a_new_cover(self):
        import importlib.util
        import tempfile
        import threading
        spec = importlib.util.spec_from_file_location('shelf_server', os.path.join(HERE, '..', 'container', 'server.py'))
        server = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(server)
        with tempfile.TemporaryDirectory() as folder:
            server.STATE = os.path.join(folder, 'reader-state.json')
            answers = []
            threads = [threading.Thread(target=lambda: answers.append(server.claim_cover('2020-01'))) for _ in range(2)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            self.assertEqual(sorted(answers), [False, True])
            self.assertEqual(server.load_state()['seen_covers'], ['2020-01'])


class RackTallyTests(unittest.TestCase):
    def test_all_verdicts_for_three_picks(self):
        import subprocess
        script = r"""
const fs=require('fs');
const src=fs.readFileSync(process.argv[1],'utf8');
const fn=src.match(/function rackTally\(books, states\)\{[\s\S]*?\n\}/)[0];
eval(fn);
const choices=[null,'want','read','loved','skip'];
for(const a of choices)for(const b of choices)for(const c of choices){
  const values=[a,b,c], books=values.map((_,i)=>({id:String(i)})), states={};
  values.forEach((value,i)=>{if(value)states[String(i)]=value});
  const actual=rackTally(books,states);
  for(const key of choices.slice(1))
    if(actual[key]!==values.filter(value=>value===key).length)process.exit(1);
}
"""
        result = subprocess.run(['node', '-e', script, os.path.join(HERE, 'design', 'app.html')],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
