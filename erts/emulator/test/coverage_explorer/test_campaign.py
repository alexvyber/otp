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
"""Cross-check an existing, quiescent PR #2 campaign using its SQL views."""

from contextlib import closing
import os
from pathlib import Path
import sqlite3
import unittest

from explorer import Campaign, MODES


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
