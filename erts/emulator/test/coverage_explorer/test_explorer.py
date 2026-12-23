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
"""Exercise the explorer with the native runner's actual schema."""

from contextlib import closing, redirect_stderr, redirect_stdout
import gzip
from http.client import HTTPConnection
from io import StringIO
import json
from pathlib import Path
import runpy
import sqlite3
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from explorer import Campaign, Explorer, positions
import serve

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from native_coverage.index import initialize

FILE = "erts/emulator/beam/unit.c"
HEADER = "erts/include/unit.h"
A, B, C = [json.dumps(["demo_SUITE", [], name, 1]) for name in "abc"]


def fixture(work):
    work.mkdir()
    path = work / "index.sqlite"
    for name in (FILE, HEADER):
        source = work / "otp" / name
        source.parent.mkdir(parents=True, exist_ok=True)
        source.write_text("/* ☃ */\nint demo() { return 1; }\n")
    with closing(sqlite3.connect(path)) as db:
        manifest = dict(commit="123", sha256="456", runtime={"otp": "30", "erts": "17", "flavor": "jit"},
                        platform="Linux", tools={"clang": "clang 19\nTarget: x"})
        initialize(db, manifest, [(A, "isolated", '[["emulator.spec",[]]]'),
                                  (B, "isolated", "[]"), (C, "review", "[]")])
        db.executemany("INSERT INTO runs(id,test,attempt,status,elapsed_ms) VALUES(?,?,?,?,?)",
                       [(1, A, 1, "failed", 1), (2, A, 1, "ok", 500), (3, A, 2, "ok", 600),
                        (4, B, 1, "ok", 400), (5, B, 2, "running", None),
                        (6, None, 1, "ok", 3), (7, None, 2, "ok", 4)])
        db.executemany("INSERT INTO points VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
            (i, FILE, "demo", 2, 1, 2, 24, int(i>1), side, FILE if i==1 else HEADER,
             2, 1, 2, 16, 0, int(i>3))
            for i, side in enumerate(["entry", "false", "true", "false", "true"], 1)])
        db.executemany("INSERT INTO hits VALUES(?,?,?)",
                       [(1, 5, 90), (2, 1, 8), (2, 2, 2), (2, 3, 5), (3, 1, 9), (3, 2, 7),
                        (4, 1, 4), (4, 4, 6), (5, 5, 88), (6, 1, 1), (7, 3, 1)])
        db.commit()
    return path


class UnionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.a = fixture(self.root / "a")
        self.b = fixture(self.root / "b")
        # A is complete only on a. The partial B on a is replaced by b.
        self.change("""
            DELETE FROM hits WHERE run<4;
            DELETE FROM runs WHERE id<4;
            UPDATE runs SET status='ok' WHERE id=5;
            UPDATE hits SET count=1 WHERE run=5;
            INSERT INTO hits VALUES(5,4,9);
            INSERT INTO hits VALUES(5,1,1);
            UPDATE points SET id=id+100;
            UPDATE hits SET point=point+100;
        """)
        self.app = Explorer(self.root, ["both=a,b"])

    def change(self, sql):
        with closing(sqlite3.connect(self.b)) as db:
            db.executescript(sql)

    def api(self, endpoint="report", **args):
        return self.app.api(endpoint, dict(build="both", **args))

    def test_complete_union_against_sql(self):
        from test_campaign import check_complete_union
        check_complete_union(self, [self.a, self.b])

    def test_merge_and_unique(self):
        self.assertEqual(self.app.api("campaigns", {}), ["both", "a", "b"])
        report = self.api()
        self.assertIs(report, self.api())
        self.assertRaises(KeyError, self.api, mode="unknown")
        self.assertEqual([report[k] for k in ("entries", "branches", "outcomes", "solo",
                         "complete", "measured", "controls", "requiredControls", "isolated")],
                         [1, 4, 4, 4, 2, 2, 4, 4, 2])
        self.assertEqual(report["statuses"], {"ok": 8, "failed": 1})
        a, b, c = report["cases"]
        self.assertEqual([a["campaign"], b["campaign"], c["campaign"]], ["a", "b", None])
        self.assertEqual([a["uniqueFunctions"], a["uniqueOutcomes"], b["uniqueOutcomes"]], [0,2,2])
        self.assertNotIn("uniqueFunctions", c)
        self.assertEqual(self.api("locations", case=1, state="solo")["total"], 2)
        self.assertEqual(self.api("matrix")["columns"][0]["hits"], [2,2])
        self.assertEqual(self.api("detail", point=4)[1]["hits"][1]["runs"], [6,9])
        self.assertEqual(self.api("compare", previous="a")["gained"], 1)
        self.assertIn("demo", self.api("source", file=FILE)["text"])
        self.assertRaises(KeyError, self.api, "source", file="../outside")
        self.assertEqual(self.api(mode="repeatable")["outcomes"], 2)
        self.assertEqual(self.api(mode="filtered")["outcomes"], 2)
        self.change("INSERT INTO hits VALUES(6,104,1)")
        detail = self.api("detail", point=4, mode="filtered")[1]
        self.assertEqual(detail["baselines"], {"a": [0,0], "b": [1,0]})
        self.assertEqual(detail["tests"], 0)
        self.assertEqual(self.api(mode="filtered")["outcomes"], 1)
        self.change("UPDATE runs SET status='failed' WHERE id=6")
        self.assertEqual(self.api(mode="filtered")["outcomes"], 0)

    def test_distinct_build_sites(self):
        self.change("UPDATE points SET expansion=2 WHERE id IN (104,105)")
        self.assertEqual(self.api()["branches"], 6)
        self.assertEqual(self.api("detail", point=4)[1]["hits"][1]["runs"], [None,None])
        new = self.api("locations", case=1, kind="false")["rows"][0]
        self.assertEqual(new["expansion"], 2)
        self.assertEqual(self.api("detail", point=new["id"])[1]["hits"][0]["runs"], [None,None])

    def test_incompatible_inputs(self):
        for spec in ["none", "=a,b", "a=a,b", "both=a,a", "both=b,"]:
            self.assertRaises(ValueError, Explorer, self.root, [spec])
        self.change("UPDATE runs SET status='failed' WHERE id=5")
        self.assertRaisesRegex(ValueError, "Overlapping", self.api)
        self.change("UPDATE runs SET status='ok' WHERE id=5;"
                    "UPDATE build SET manifest=replace(manifest,'456','789')")
        self.assertRaisesRegex(ValueError, "Overlapping", self.api)
        self.change("UPDATE build SET manifest=replace(manifest,'789','456');"
                    "UPDATE cases SET disposition='review'")
        self.assertRaisesRegex(ValueError, "plans", self.api)
        self.change("UPDATE points SET expansion=0")
        self.assertRaisesRegex(ValueError, "Duplicate", self.api)
        self.change("UPDATE build SET manifest=replace(manifest,'123','1234')")
        self.assertRaisesRegex(ValueError, "Incompatible", self.api)

    def test_duplicate_complete(self):
        self.change("INSERT INTO runs(id,test,attempt,status) SELECT 8,id,1,'ok' FROM cases "
                    "ORDER BY id LIMIT 1;"
                    "INSERT INTO runs(id,test,attempt,status) SELECT 9,test,2,'ok' FROM runs WHERE id=8")
        self.assertRaisesRegex(ValueError, "Overlapping", self.api)


class ExplorerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = fixture(self.root / "work")
        self.app = Explorer(self.root)

    def api(self, endpoint, **args):
        return self.app.api(endpoint, dict(build="work", **args))

    def edit(self, sql):
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript(sql)

    def test_inventory_and_denominators(self):
        self.assertEqual(self.app.api("campaigns", {}), ["work"])
        self.assertEqual(Explorer(self.path.parent).discover(), {"work": self.path})
        report = self.api("report")
        self.assertEqual(report["build"]["compiler"], "clang 19")
        self.assertEqual(report["statuses"], {"failed": 1, "running": 1, "ok": 5})
        self.assertEqual([report[k] for k in ("measured", "complete", "controls", "owners")],
                         [2, 1, 2, 1])
        self.assertEqual([report[k] for k in ("entries", "functions", "branches", "outcomes", "solo")],
                         [1, 1, 4, 3, 3])
        self.assertEqual(len(report["files"]), 2)
        a, b, c = report["cases"]
        self.assertEqual(a["attempts"], [[1, "failed", 1], [1, "ok", 500], [2, "ok", 600]])
        self.assertEqual(b["outcomes"], 1)
        self.assertNotIn("functions", c)
        self.assertEqual(c["kind"], "review")

    def test_pairing_and_raw_evidence(self):
        yes, no = self.api("detail", point="2")
        self.assertEqual([yes["id"], no["id"]], [3, 2])
        self.assertEqual(yes["idle"], [0, 1])
        self.assertEqual(no["hits"][0], {"case": 0, "runs": [2, 7], "included": True})
        self.assertEqual(no["hits"][1], {"case": 1, "runs": [0, None], "included": False})
        self.assertEqual(self.api("detail", point=5)[0]["tests"], 0)
        self.assertEqual(self.api("detail", point=5)[0]["expansion"], 1)
        self.assertEqual(yes["expansion"], 0)
        self.assertEqual(self.api("detail", point=4)[1]["tests"], 1)
        self.assertEqual(len(self.api("detail", point=1)), 1)
        self.assertEqual(list(positions((1 << 2257) | 2)), [1, 2257])

    def test_modes(self):
        repeat = self.api("report", mode="repeatable")
        self.assertEqual((repeat["functions"], repeat["outcomes"]), (1, 1))
        self.assertNotIn("outcomes", repeat["cases"][1])
        filtered = self.api("report", mode="filtered")
        self.assertEqual((filtered["functions"], filtered["outcomes"]), (0, 1))
        self.assertEqual(self.api("detail", mode="filtered", point=1)[0]["hits"][0],
                         {"case": 0, "runs": [8, 9], "included": False})
        self.edit("UPDATE runs SET status='failed' WHERE id=7")
        incomplete = self.api("report", mode="filtered")
        self.assertEqual((incomplete["controls"], incomplete["outcomes"]), (1, 0))
        self.assertEqual(self.api("detail", point=3)[0]["idle"], [0, None])
        with self.assertRaises(ValueError):
            self.api("compare", mode="filtered", previous="work")

    def test_source_and_filters(self):
        src = self.api("source", file=HEADER)
        self.assertIn("☃", src["text"])
        self.assertEqual(len(src["points"]), 4)
        self.assertEqual(src["points"][0]["owner"], FILE)
        self.assertEqual(self.api("locations", state="solo", kind="branch")["total"], 3)
        self.assertEqual(self.api("locations", state="gap")["rows"][0]["id"], 5)
        self.assertEqual(self.api("locations", kind="entry", q="DEMO")["total"], 1)
        self.assertEqual(self.api("locations", case="0", kind="false", q="unit.h:2")["total"], 1)
        self.assertEqual(self.api("locations", file=HEADER, offset=3)["rows"][0]["id"], 5)
        self.assertEqual(self.api("locations", q="absent")["total"], 0)
        self.assertEqual(self.api("locations", q="DEMO:part")["total"], 0)
        self.edit("UPDATE points SET line=20 WHERE id=2")
        self.assertEqual(self.api("locations", q="unit.h:2")["total"], 3)
        self.assertEqual(self.api("locations", file=FILE, kind="branch")["total"], 0)
        self.assertEqual(self.api("locations", case="1", kind="true")["total"], 0)
        with self.assertRaises(ValueError):
            self.api("locations", case="2")
        with self.assertRaises(ValueError):
            self.api("locations", offset="-1")

    def test_gap_ranking(self):
        self.edit("""
            INSERT INTO points SELECT 11,owner,'missed',8,1,9,2,ordinal,side,source,
              line,col,last_line,last_col,file_id,expansion FROM points WHERE id=1;
            INSERT INTO points SELECT 12,owner,'missed',8,1,9,2,ordinal,side,source,
              line,col,last_line,last_col,file_id,expansion FROM points WHERE id=2;
        """)
        gaps = self.api("gaps")
        self.assertEqual([(r["symbol"], r["missing"], r["total"], r["entryMissing"])
                          for r in gaps["rows"]], [("missed",2,2,True), ("demo",1,5,False)])
        self.assertEqual(self.api("gaps", kind="entry")["total"], 1)
        self.assertEqual(self.api("gaps", q="MISSED", kind="branch")["rows"][0]["id"], 12)
        self.assertEqual(self.api("gaps", offset=1)["rows"][0]["id"], 5)
        self.assertEqual(self.api("gaps", mode="filtered")["rows"][0]["symbol"], "demo")
        self.assertEqual(self.api("locations", function=12, state="gap")["total"], 2)
        self.assertEqual(self.api("locations", function=1, state="gap")["total"], 1)
        self.assertRaises(ValueError, self.api, "gaps", offset=-1)

    def test_bounded_pages(self):
        self.edit("""
            WITH RECURSIVE n(i) AS (SELECT 10 UNION ALL SELECT i+1 FROM n WHERE i<65)
            INSERT INTO points SELECT i,'erts/emulator/beam/'||i,'foo',1,1,1,2,0,'entry',
            'erts/emulator/beam/unit.c',1,1,1,2,0,0 FROM n;
        """)
        first = self.api("locations")
        second = self.api("locations", offset="40")
        self.assertEqual((first["total"], len(first["rows"]), len(second["rows"])), (61, 40, 21))
        self.assertEqual(len({p["id"] for p in first["rows"]+second["rows"]}), 61)
        ranked = self.api("gaps", kind="entry")
        self.assertEqual((ranked["total"], len(ranked["rows"])), (56, 40))
        next_page = self.api("gaps", kind="entry", offset=40)
        self.assertEqual(len({r["id"] for r in ranked["rows"] + next_page["rows"]}), 56)
        self.assertEqual(len(self.api("matrix", metric="entry")["columns"]), 10)
        self.assertEqual(len(self.api("matrix", metric="entry", offset="50")["columns"]), 7)

    def test_matrix(self):
        raw = self.api("matrix")
        self.assertEqual(raw, {"total": 1, "tests": [0, 1], "columns": [
            {"label": FILE, "hits": [2, 1], "links": [2, 4], "total": 4}]})
        area = self.api("matrix", level="area", metric="entry", mode="filtered")
        self.assertEqual(area["tests"], [0])
        self.assertEqual(area["columns"], [dict(label="erts/emulator/beam", total=1,
                                                hits=[0], links=[None])])
        fn = self.api("matrix", level="function", q="DEMO", mode="repeatable")
        self.assertEqual(fn["columns"][0]["label"], FILE+":2 demo")
        self.assertEqual(fn["columns"][0]["hits"], [1])
        self.assertEqual(self.api("matrix", q="none")["columns"], [])

    def test_compare_by_source_identity(self):
        fixture(self.root / "previous")
        self.edit("""
            DELETE FROM hits WHERE point=2;
            INSERT INTO hits VALUES(2,5,5);
            UPDATE points SET id=id+100;
            UPDATE hits SET point=point+100;
            UPDATE points SET start_col=2 WHERE id=101;
        """)
        change = self.api("compare", previous="previous")
        self.assertEqual([change[k] for k in ("shared", "added", "removed", "gained", "lost")],
                         [4, 1, 1, 1, 1])
        self.assertEqual(change["previousTests"], 2)

    def test_same_index_updates(self):
        before = self.api("report")
        self.assertIs(before, self.api("report"))
        self.edit("UPDATE runs SET status='failed' WHERE test IS NOT NULL")
        report = self.api("report")
        self.assertEqual(report["measured"], 0)
        self.assertEqual(report["functions"], 0)
        self.assertEqual(self.api("matrix")["tests"], [])
        with self.assertRaises(ValueError):
            self.api("compare", previous="work")
        self.edit("UPDATE runs SET attempt=3 WHERE id=6")
        with self.assertRaises(ValueError):
            Campaign(self.path)

    def test_unavailable_paths(self):
        with self.assertRaises(KeyError):
            self.api("source", file="erts/other.c")
        with self.assertRaises(KeyError):
            self.api("other")
        with self.assertRaises(KeyError):
            self.api("report", mode="other")
        with self.assertRaises(KeyError):
            self.app.api("report", {"build": "../work"})
        source = self.path.parent / "otp" / HEADER
        source.unlink()
        with self.assertRaises(FileNotFoundError):
            self.api("source", file=HEADER)
        source.symlink_to(self.path)
        with self.assertRaises(FileNotFoundError):
            self.api("source", file=HEADER)
        self.assertFalse(Explorer(self.root / "empty").discover())

    def test_http(self):
        assets = self.root / "assets"
        assets.mkdir()
        (assets / "index.html").write_text("<html>")
        (assets / "app.js").write_bytes(b"x" * 2048)
        with serve.server(self.root, 0, assets) as server:
            self.assertEqual(server.server_address[0], "127.0.0.1")
            thread = threading.Thread(target=server.serve_forever, kwargs=dict(poll_interval=0.01))
            thread.start()
            try:
                def fetch(url, expected=200, method="GET", encoding="identity"):
                    with closing(HTTPConnection(*server.server_address, timeout=5)) as http:
                        http.request(method, url, headers={"Accept-Encoding": encoding})
                        result = http.getresponse()
                        self.assertEqual(result.status, expected)
                        body = result.read()
                        return body, result.headers

                body, headers = fetch("/")
                self.assertEqual(body, b"<html>")
                self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
                self.assertEqual(headers["Cache-Control"], "no-store")
                body, headers = fetch("/app.js", encoding="gzip")
                self.assertEqual(headers["Content-Encoding"], "gzip")
                self.assertEqual(gzip.decompress(body), b"x"*2048)
                self.assertEqual(fetch("/app.js")[0], b"x"*2048)
                self.assertEqual(json.loads(fetch("/api/campaigns")[0]), ["work"])
                self.assertEqual(json.loads(fetch("/api/report?build=work")[0])["measured"], 2)
                fetch("/api/detail?build=work&point=abc", 404)
                fetch("/api/report?build=absent", 404)
                fetch("/../work/index.sqlite", 404)
                fetch("/missing", 404)
                fetch("/api/report", 501, method="POST")
            finally:
                server.shutdown()
                thread.join()

    def test_cli(self):
        with patch.object(sys, "argv", ["serve.py", "--root", str(self.root)]):
            with patch.object(Path, "is_file", return_value=False), redirect_stderr(StringIO()):
                with self.assertRaises(SystemExit):
                    serve.main()
            with patch("http.server.ThreadingHTTPServer") as server, \
                    patch.object(Path, "is_file", return_value=True), redirect_stdout(StringIO()):
                runpy.run_module("serve", run_name="__main__")
                self.assertEqual(server.call_args.args[0], ("127.0.0.1", 8765))
                server.return_value.__enter__.return_value.serve_forever.assert_called_once()
