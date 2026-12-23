# %CopyrightBegin%
#
# SPDX-License-Identifier: Apache-2.0
#
# Copyright 2026 alexvyber <95688435+alexvyber@users.noreply.github.com>
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# %CopyrightEnd%
"""Cross-check quiescent campaign data against the underlying SQL rows."""

from collections import Counter
from contextlib import closing
from dataclasses import astuple
import os
from pathlib import Path
import sqlite3
import unittest

from explorer import Campaign, Combined, MODES


@unittest.skipUnless(os.environ.get("CAMPAIGN"), "set CAMPAIGN to a completed WORK directory")
class CampaignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = Path(os.environ["CAMPAIGN"]).resolve() / "index.sqlite"
        cls.c = Campaign(cls.path)

    def test_sites_and_attempts(self):
        c = self.c
        self.assertTrue(c.measured)
        self.assertTrue(c.points)
        with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA temp_store=MEMORY")
            for mode in MODES:
                with self.subTest(mode=mode):
                    view = c.views[mode]
                    masks = dict.fromkeys(c.points, 0)
                    bits = {i: 1 << bit for bit, i in enumerate(c.measured)}
                    rows = db.execute(f"SELECT test, point FROM {mode} WHERE test IS NOT NULL")
                    for test, point in rows:
                        masks[point] |= bits[c.keys[test]]
                    self.assertEqual(len(view.masks), len(masks))
                    for point, expected in masks.items():
                        self.assertEqual(view.masks[point], expected, (mode, point))
            # Check the displayed detail payload too. An accurate reachability
            # mask alone does not establish that the inspector shows raw counts.
            runs = {(c.keys[k] if k else -1, a): {} for k, a in db.execute(
                "SELECT test,attempt FROM runs WHERE status='ok'")}
            for key, attempt, point, n in db.execute("SELECT * FROM raw"):
                runs[c.keys[key] if key else -1, attempt][point] = n
            for group in c.conditions.values():
                details = c.views["raw"].detail(group[0].id)
                self.assertEqual({p["id"] for p in details}, {p.id for p in group})
                for p in details:
                    hits = {h["case"]: h["runs"] for h in p["hits"]}
                    hits[-1] = p["idle"]
                    for case in [-1, *c.measured]:
                        for attempt in (1, 2):
                            run = runs.get((case, attempt))
                            expected = None if run is None else run.get(p["id"], 0)
                            self.assertEqual(hits[case][attempt-1], expected, (case, attempt, p["id"]))

    def test_source_spans(self):
        for name, points in self.c.files.items():
            n = len(self.c.source(name).splitlines())
            for p in points:
                self.assertTrue(1 <= p.line <= p.last <= n, (name, p))


def check_complete_union(test, paths):
    """Independently transpose positive SQL rows into two test bitsets per site."""
    members = {}
    owners = {}
    expected = {mode: {} for mode in MODES}
    for path in paths:
        name = path.parent.name
        members[name] = Campaign(path)
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            keys = [k for k, in db.execute(
                "SELECT id FROM cases WHERE disposition='isolated' ORDER BY id")]
            runs = {}
            rows = db.execute("SELECT test,attempt,id FROM runs WHERE status='ok'")
            for key, attempt, run in rows:
                runs.setdefault(key, {})[attempt] = run
            valid = {}
            for key, pair in runs.items():
                if set(pair) != {1, 2}:
                    continue
                if key is not None:
                    test.assertNotIn(key, owners)
                    owners[key] = name
                bit = 0 if key is None else 1 << keys.index(key)
                for attempt, run in pair.items():
                    valid[run] = (attempt - 1, bit)

            # Use SQL column identities directly, independent of Point.identity,
            # the display ID allocation and the explorer's per-test unions.
            sites = {r[0]: r[1:] for r in db.execute("SELECT * FROM points")}
            pair_masks = {point: [0, 0] for point in sites}
            idle = set()
            for run, point in db.execute("SELECT run,point FROM hits WHERE count>0"):
                if run in valid:
                    slot, bit = valid[run]
                    if bit:
                        pair_masks[point][slot] |= bit
                    else:
                        idle.add(point)
            for point, (a, b) in pair_masks.items():
                for mode, mask in (("raw", a | b), ("repeatable", a & b),
                                   ("filtered", 0 if point in idle else a & b)):
                    table = expected[mode]
                    site = sites[point]
                    table[site] = table.get(site, 0) | mask

    test.assertEqual(set(keys), set(owners))
    combined = Combined(members)
    test.assertEqual(combined.controls, 2 * len(paths))
    test.assertEqual(len(combined.measured), len(keys))
    for mode in MODES:
        view = combined.views[mode]
        test.assertEqual(len(combined.points), len(expected[mode]))
        solo = Counter()
        for point, p in combined.points.items():
            mask = expected[mode][astuple(p)[1:]]
            test.assertEqual(mask, view.masks[point], (mode, point))
            if mask.bit_count() == 1:
                field = "uniqueFunctions" if p.side == "entry" else "uniqueOutcomes"
                solo[mask.bit_length() - 1, field] += 1
        for bit, key in enumerate(keys):
            case = view.report["cases"][combined.keys[key]]
            test.assertEqual(case["campaign"], owners[key])
            test.assertEqual(case["ok"], 2)
            for field in ("uniqueFunctions", "uniqueOutcomes"):
                test.assertEqual(case[field], solo[bit, field], (mode, key, field))


@unittest.skipUnless(os.environ.get("CAMPAIGN_SET"), "set CAMPAIGN_SET to completed shards")
class CombinedTests(unittest.TestCase):
    def test_complete_union(self):
        paths = [Path(p).resolve() / "index.sqlite"
                 for p in os.environ["CAMPAIGN_SET"].split(os.pathsep)]
        check_complete_union(self, paths)
