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
"""Exercise the coordinator and run a real C/C++ and Common Test control."""

import contextlib
import io
import json
import os
from pathlib import Path
import re
import runpy
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import coverage

HERE = Path(__file__).resolve().parent
WORK = Path(os.environ["WORK"]).resolve()
cov = coverage.Coverage(config_file=False, branch=True, data_file=None,
                        include=[str(HERE / "*.py")], omit=[str(HERE / "tests.py")])
cov.start()
from . import build, index, plan, profiles, runner

SUITE = "beam_SUITE"
CASE = "heap_sizes"
LABEL = SUITE + ":" + CASE
ID = [SUITE, [], CASE, 1]
KEY = json.dumps(ID)
OTHER = json.dumps([SUITE, [], "fconv", 1])
CATALOG = [(KEY, "isolated", "[]")]
RUNTIME = dict(otp="30", erts="17.1.3", flavor="jit")
LOG = ("=cases 1\n" + "".join(f"=case {SUITE}:{name}\n=result ok\n"
                           for name in ("init_per_suite", CASE, "end_per_suite"))
       + "=finished today\n=successful 1\n=failed 0\n=auto_skipped 0\n=user_skipped 0\n")


def function():
    return dict(name="test_func", filenames=["/otp/erts/emulator/beam/unit.c", "/otp/mac.h"],
                regions=[[4, 2, 8, 3, 1, 0, 0, 0]], count=1,
                branches=[[7, 2, 7, 10, 1, 0, 1, 0, 4]])


def points(*funcs):
    return profiles.decode(dict(type="llvm.coverage.json.export", version="2.0.1",
                                data=[dict(functions=funcs)]), Path("/otp"))


class Temp(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)


class Planner(Temp):
    def test_build(self):
        with patch.object(subprocess, "check_output", return_value="revision\n"), \
                patch.object(subprocess, "run") as call:
            def create(command, **opts):
                if "worktree" in command:
                    tree = self.work / "otp/bin"
                    (tree / "target").mkdir(parents=True)
                    (tree / "target/beam.smp").write_bytes(b"vm")
                    (tree / "start.boot").write_bytes(b"boot")

            call.side_effect = create
            build.build(self.work, "HEAD", 4)
            self.assertIn("-j4", call.call_args.args[0])
            self.assertIn("-fcoverage-mapping", str(call.call_args))
            self.assertRaises(ValueError, build.build, self.work, "HEAD", 1)
            manifest = json.loads((self.work / "build.json").read_text())
            plan.verify_build(self.work, manifest)
            (self.work / "otp/bin/start.boot").write_bytes(b"changed")
            self.assertRaises(ValueError, plan.verify_build, self.work, manifest)

    def test_environment(self):
        with patch.dict(os.environ, {"ERL_FLAGS": "external", "EXAMPLE": "omit"}):
            env = build.environment(self.work)
        self.assertEqual(env["HOME"], str(self.work))
        self.assertNotIn("ERL_FLAGS", env)
        self.assertNotIn("EXAMPLE", env)

    def test_tool_mismatch(self):
        manifest = {"tools": {"llvm-cov": "other"}}
        (self.work / "build.json").write_text(json.dumps(manifest))
        with patch.object(plan, "verify_build"):
            self.assertRaisesRegex(ValueError, "llvm-cov changed",
                                   plan.prepare, self.work, self.work)

    def test_classes(self):
        def classify(suite=SUITE, mode=None, props=(), case=CASE, n=1, skipped=False):
            groups = [dict(mode=mode, properties=props)] if mode else []
            row = dict(id=[suite, ["g"] if mode else [], case, n], groups=groups)
            return plan.disposition(row, [("spec", ["why"] if skipped else [])])

        self.assertEqual(classify(skipped=True), "skipped")
        self.assertEqual(classify(), "isolated")
        self.assertEqual(classify(n=2), "review")
        self.assertEqual(classify(case="new_test"), "review")
        for suite in ("a_SUITE", "z_SUITE"):
            self.assertEqual(classify(suite), "cross-suite")
        for mode in ("parallel", "sequence"):
            self.assertEqual(classify(mode=mode, props=[mode]), mode)
        self.assertEqual(classify(mode="serial"), "group")
        self.assertEqual(classify(mode="serial", props=[{"repeat": 10}]), "repeat")

    def test_bad_inventory(self):
        row = dict(id=ID, testcase=CASE, groups=[], occurrence=1, skip_reasons=[])
        suite = dict(suite=SUITE, cases=[row])
        report = dict(schema=1, spec="all", unresolved=0, case_count=1,
                      reports=[dict(spec="a", suites=[suite])],
                      case_index=[dict(id=ID, specs=["a"])])
        self.assertEqual(plan.catalog(report)[0][:2], (KEY, "isolated"))
        for changes in (dict(schema=9), dict(unresolved=1), dict(spec="one"),
                        dict(case_index=[]), dict(case_count=2),
                        dict(reports=report["reports"] * 2)):
            self.assertRaises(ValueError, plan.catalog, dict(report, **changes))
        row["testcase"] = "wrong"
        self.assertRaises(ValueError, plan.catalog, report)

    def test_choices(self):
        mixed = CATALOG + [(OTHER, "group", "[]")]
        self.assertEqual(index.select(mixed, "", "", True), [KEY])
        self.assertEqual(index.select(CATALOG, "", SUITE, False), [KEY])
        for args in [(LABEL, SUITE, False), ("", "", False), ("", SUITE, False),
                     ("unknown", "", False)]:
            self.assertRaises(ValueError, index.select, mixed, *args)


class Observations(Temp):
    def setUp(self):
        super().setUp()
        self.log = self.work / "ct_run.1/cases.logs/run.1/suite.log"
        self.log.parent.mkdir(parents=True)
        self.log.write_text(LOG)
        self.events = self.work / "events.jsonl"
        self.events.write_text("".join(json.dumps(dict(phase=p, suite=SUITE, testcase=CASE,
                                                      groups=[])) + "\n"
                                       for p in ("start", "finish")))
        self.result = self.work / "result.json"
        self.result.write_text(json.dumps(dict(RUNTIME, pid=42, counts=[1, 0, 0, 0])))
        self.raw = self.work / "42.profraw"
        self.raw.write_bytes(b"llvm")

    def check(self):
        return profiles.verify(self.work, SUITE, CASE, 42, RUNTIME)

    def test_identity(self):
        self.assertEqual(self.check(), self.raw)
        for word in ("start", "finish", CASE, "[]"):
            text = self.events.read_text()
            self.events.write_text(text.replace(word, '["a"]' if word == "[]" else "bad"))
            self.assertRaises(ValueError, self.check)
            self.events.write_text(text)
        self.assertRaises(ValueError, profiles.verify, self.work, SUITE, CASE, 43, RUNTIME)

    def test_failure_and_skips(self):
        for counts, error in (([0, 0, 1, 0], profiles.Skipped), ([0, 0, 0, 1], profiles.Skipped),
                              ([0, 1, 0, 0], ValueError), ([2, 0, 0, 0], ValueError)):
            self.result.write_text(json.dumps(dict(RUNTIME, pid=42, counts=counts)))
            self.assertRaises(error, self.check)

    def test_log(self):
        for token in ("=result ok", "init_per_suite", "end_per_suite", "=finished",
                      "=cases 1", "=successful 1", "=failed 0", "=user_skipped 0", "=auto_skipped 0"):
            self.assertRaises(ValueError, profiles.verify_log, LOG.replace(token, "bad"),
                              SUITE, CASE)
        self.assertRaises(ValueError, profiles.verify_log, LOG + LOG, SUITE, CASE)

    def test_bad_profiles(self):
        other = self.work / "43.profraw"
        other.write_bytes(b"child")
        self.assertRaises(ValueError, self.check)
        self.raw.unlink()
        self.assertRaises(ValueError, self.check)
        other.unlink()
        self.assertRaises(ValueError, self.check)
        self.raw.touch()
        self.assertRaises(ValueError, self.check)

    def test_measure(self):
        manifest = dict(runtime=RUNTIME, binary="bin/beam.smp", elf_id="abc")
        with patch.object(profiles, "launch", return_value=42) as start, \
                patch.object(profiles, "export", return_value=123):
            pid, sha, hits = profiles.measure(self.work, manifest, self.work, self.work,
                                               SUITE, CASE, 10)
        self.assertEqual((pid, sha, hits), (42, build.digest(self.raw), 123))
        self.assertIn("%p.profraw", start.call_args.args[2]["LLVM_PROFILE_FILE"])

    def test_launch(self):
        for command, error in ((["true"], None), (["false"], ValueError),
                               (["sleep", "10"], subprocess.TimeoutExpired)):
            folder = self.work / command[0]
            folder.mkdir()
            args = (command, folder, build.environment(folder), 0.2)
            if error:
                self.assertRaises(error, profiles.launch, *args)
            else:
                self.assertGreater(profiles.launch(*args), 0)


class Native(Temp):
    def test_native(self):
        src = self.work / "erts/emulator/beam"
        src.mkdir(parents=True)
        (src / "main.cpp").write_text('extern "C" int probe(int);\n'
                                      'int main(int n, char**) { return probe(n); }\n')
        (src / "probe.c").write_text("int probe(int i) { if (i == 1) return 0; return 1; }\n")
        flags = build.FLAGS.split()
        binary = src / "probe"
        subprocess.run(["clang", *flags, "-c", "probe.c"], cwd=src, check=True)
        subprocess.run(["clang++", *flags, "main.cpp", "probe.o", "-o", binary],
                       cwd=src, check=True)
        notes = profiles.llvm("llvm-readelf", "-n", binary)
        elf_id = re.search(rb"Build ID: (\w+)", notes)[1].decode()
        raw = src / "one.profraw"
        subprocess.run([binary], env=dict(LLVM_PROFILE_FILE=str(raw)), check=True)
        counters = profiles.export(raw, binary, self.work, elf_id)
        self.assertEqual({(k[1], k[7]): n for k, n in counters.items()},
                         {("main", "entry"): 1, ("probe", "entry"): 1,
                          ("probe", "true"): 1, ("probe", "false"): 0})
        self.assertRaises(ValueError, profiles.export, raw, binary, self.work, "wrong")
        raw.write_bytes(b"corrupt")
        self.assertRaises(subprocess.CalledProcessError, profiles.export, raw, binary,
                          self.work, elf_id)
        self.assertRaises(ValueError, profiles.llvm, "sh", "-c", "echo warning >&2")

    def test_ambiguity(self):
        self.assertRaises(ValueError, points, function(), function())
        self.assertRaises(ValueError, points, dict(function(), count=-1))
        self.assertRaises(ValueError, points, dict(function(), filenames=["/otp/other.c", "h"]))
        bad = function()
        bad["branches"][0][-1] = 9
        self.assertRaises(ValueError, points, bad)
        self.assertRaises(ValueError, profiles.decode, {"type": "x"}, self.work)
        self.assertRaises(ValueError, profiles.decode,
                          dict(type="llvm.coverage.json.export", version="3"), self.work)

    def test_macro_and_same_line(self):
        fn = function()
        fn["branches"] *= 2
        p = points(fn)
        self.assertEqual(len(p), 5)
        self.assertEqual({k[8] for k in p if k[7] != "entry"}, {"mac.h"})
        self.assertEqual({k[6] for k in p if k[7] != "entry"}, {0, 1})

class Database(Temp):
    def setUp(self):
        super().setUp()
        self.db = sqlite3.connect(self.work / "index.sqlite")
        self.addCleanup(self.db.close)
        self.ids = index.initialize(self.db, {}, CATALOG)
        self.points = points(function())

    def insert(self, key, n, data):
        cur = self.db.execute("INSERT INTO runs(test,attempt,status) VALUES(?,?,'running')",
                              (key, n))
        self.db.commit()
        self.ids = index.accept(self.db, self.ids, cur.lastrowid, 10, (22, "hash", data))

    def test_index_guard(self):
        self.insert(KEY, 1, self.points)
        self.assertEqual(self.ids, index.initialize(self.db, {}, CATALOG))
        self.assertRaises(ValueError, index.initialize, self.db, {"sha": "x"}, CATALOG)
        self.assertRaises(ValueError, index.initialize, self.db, {}, [])
        self.assertRaises(ValueError, self.insert, KEY, 2, points(dict(function(), name="new")))
        self.assertRaises(sqlite3.IntegrityError, self.insert, KEY, 1, self.points)
        self.assertEqual(self.db.execute("SELECT count(*) FROM hits").fetchone()[0], 2)
        index.initialize(self.db, {}, CATALOG)
        self.assertEqual(index.summary(self.db)["statuses"], {"interrupted": 2, "ok": 1})

    def test_views(self):
        control = {k: int(k[7] == "entry") for k in self.points}
        self.insert(KEY, 1, self.points)
        self.insert(None, 1, control)
        self.assertFalse(list(index.query(self.db, LABEL, view="repeatable")))
        self.insert(KEY, 2, self.points)
        self.assertEqual(len(list(index.query(self.db, LABEL, view="repeatable"))), 2)
        self.assertFalse(list(index.query(self.db, LABEL, view="filtered")))
        self.insert(None, 2, control)
        filtered, = index.query(self.db, LABEL, view="filtered")
        self.assertEqual(filtered["side"], "true")
        rows = list(index.query(self.db, function="test_func", source="mac.h:7"))
        self.assertEqual([x["test"] for x in rows].count(ID), 2)
        self.assertEqual({x["side"] for x in rows}, {"true", "false"})
        gap, = index.query(self.db, gaps=True)
        self.assertEqual(gap["side"], "false")
        summary, = index.query(self.db)
        self.assertEqual(summary["measured"], 1)
        self.assertEqual(summary["complete"], 1)
        self.assertEqual(summary["hits"], {"entry": 1, "true": 1})

    def test_bad_queries(self):
        self.assertRaises(ValueError, list, index.query(self.db, view="no-such-view"))
        self.assertRaises(ValueError, list, index.query(self.db, LABEL))
        self.insert(None, 1, self.points)
        self.insert(KEY, 1, self.points)
        self.db.execute("INSERT INTO cases VALUES(?, 'isolated', '[]')", (OTHER,))
        self.assertRaises(ValueError, list, index.query(self.db, SUITE + ":fconv"))
        self.assertRaises(ValueError, list, index.query(self.db, LABEL, gaps=True))
        self.assertRaises(ValueError, list, index.query(self.db, source="missing-line"))

    def test_retry_and_resume(self):
        args = (self.work, {"ALL": "1", "RETRIES": "1"}, 1)
        result = (42, "profile", self.points)
        with patch.object(plan, "prepare", return_value=({}, CATALOG)), \
                patch.object(plan, "verify_build"), contextlib.redirect_stdout(io.StringIO()), \
                patch.object(profiles, "measure", side_effect=[ValueError("broken"),
                             result, result, result, result]) as measure:
            runner.run(*args)
            self.assertEqual(measure.call_count, 5)
            runner.run(*args)
            self.assertEqual(measure.call_count, 5)
        self.assertEqual(index.summary(self.db)["statuses"], {"failed": 1, "ok": 4})
        self.assertEqual(len(set(r[0] for r in self.db.execute("SELECT folder FROM runs"))), 5)

    def test_unaccepted(self):
        with patch.object(profiles, "measure", side_effect=profiles.Skipped("skip")), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertRaises(RuntimeError, runner.campaign, self.db, self.work, {}, CATALOG,
                              self.work, [KEY], 2, 1, 0)
        self.assertEqual(index.summary(self.db)["statuses"], {"skipped": 4})
        self.assertEqual(index.summary(self.db)["points"], {})

    def test_timeout(self):
        with patch.object(profiles, "measure", side_effect=subprocess.TimeoutExpired("vm", 3)), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertRaises(RuntimeError, runner.campaign, self.db, self.work, {}, CATALOG,
                              self.work, [KEY], 2, 1, 0)
        self.assertEqual(index.summary(self.db)["statuses"], {"timeout": 4})

    def test_interrupted_write(self):
        invalid = dict(self.points)
        invalid[next(iter(invalid))] = -1
        self.assertRaises(sqlite3.IntegrityError, self.insert, KEY, 1, invalid)
        self.assertEqual(index.summary(self.db)["points"], {})
        self.assertEqual(self.db.execute("SELECT count(*) FROM hits").fetchone()[0], 0)

    def test_cli(self):
        env = dict(WORK=str(self.work), JOBS="2", OTP_REV="HEAD")
        with patch.object(build, "build") as cmd:
            runner.main("build", env)
            cmd.assert_called_once_with(self.work, "HEAD", 2)
        with patch.object(runner, "run") as cmd:
            runner.main("run", env)
            cmd.assert_called_once_with(self.work, env, 2)
        with patch.dict(os.environ, env, clear=True), \
                patch.object(sys, "argv", ["native_coverage", "query"]), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            runpy.run_module("native_coverage", run_name="__main__")
        self.assertEqual(json.loads(out.getvalue())["measured"], 0)
        self.assertRaises(ValueError, runner.main, "other", env)
        for opts in ({}, dict(env, JOBS="0"), dict(env, RETRIES="-1"), dict(env, TIMEOUT="0")):
            self.assertRaises(ValueError, runner.main, "run", opts)


class BuiltOTP(Temp):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory(dir=WORK)
        cls.addClassCleanup(tmp.cleanup)
        cls.ebin = Path(tmp.name)
        cls.manifest, cls.cases = plan.prepare(WORK, cls.ebin)

    def test_inventory(self):
        self.assertEqual(len(self.cases), 2258)
        self.assertEqual(len(index.select(self.cases, "", "", True)), 12)
        self.assertEqual(self.manifest["runtime"]["flavor"], "jit")

    def test_probe(self):
        pid, sha, counters = profiles.measure(WORK, self.manifest, self.ebin,
                                              self.work, SUITE, CASE, 180)
        self.assertEqual(build.digest(self.work / f"{pid}.profraw"), sha)
        heap = [(k, n) for k, n in counters.items() if k[1] == "erts_heap_sizes"]
        self.assertEqual([n for k, n in heap if k[7] == "entry"], [1])
        self.assertTrue(any(k[7] == "true" and n > 0 for k, n in heap))
        self.assertTrue(any(k[7] == "false" and n > 0 for k, n in heap))
        self.assertTrue(any(k[0].endswith(".cpp") for k in counters))

    def test_hook(self):
        # Use the actual idle CT run for Erlang statement and clause coverage.
        expr = """
            [Dir,Log,Source] = init:get_plain_arguments(),
            {ok,_} = cover:start(),
            Mods = [native_coverage_cth,native_idle_SUITE],
            [begin
                 {ok,M} = cover:compile(filename:join(Source,atom_to_list(M)++".erl"))
             end || M <- Mods],
            [idle] = native_idle_SUITE:all(),
            ok = native_coverage_cth:run(Dir, Log, "native_idle_SUITE", "idle"),
            [begin
                 {ok,{M,{Hit,0}}} = cover:analyse(M,coverage,module),
                 {ok,Calls} = cover:analyse(M,calls,clause),
                 [] = [K || {K,0} <- Calls],
                 io:format("~p ~B/~B lines, ~B clauses~n",[M,Hit,Hit,length(Calls)])
             end || M <- Mods], halt().
        """
        subprocess.run([WORK / "otp/bin/erl", *profiles.VM_ARGS, "-pa", self.ebin, "-eval", expr,
                        "-extra", self.ebin, self.work, HERE],
                       cwd=self.work, env=build.environment(self.work), check=True, timeout=180)
        self.assertEqual(json.loads((self.work / "result.json").read_text())["counts"],
                         [1, 0, 0, 0])


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    cov.stop()
    percentage = cov.report(show_missing=True, precision=2)
    sys.exit(0 if result.wasSuccessful() and percentage == 100 else 1)
