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
"""Resume a campaign with one coordinator, private VMs and one SQLite writer."""

from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import time

from . import build, index, plan, profiles


def attempt(work, manifest, ebin, folder, key, timeout):
    start = time.monotonic()
    suite, _, case, _ = json.loads(key) if key else ("native_idle_SUITE", [], "idle", 1)
    result = profiles.measure(work, manifest, ebin, folder, suite, case,
                              timeout or (600 if f"{suite}:{case}" in profiles.TIMETRAPS else 180))
    return round((time.monotonic() - start) * 1000), result


def campaign(db, work, manifest, catalog, ebin, keys, jobs, timeout, retries):
    ids = index.initialize(db, manifest, catalog)
    done = set(db.execute("SELECT test,attempt FROM runs WHERE status='ok'"))
    todo = [(key, n) for n in (1, 2) for key in [None, *keys] if (key, n) not in done]
    for _ in range(retries + 1):
        pending = deque()
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            # A completed future retains a full LLVM counter set. Bound both
            # the number of live results and the number of 'running' rows.
            queue, todo = deque(todo), []
            while queue or pending:
                while queue and len(pending) < jobs:
                    key, n = queue.popleft()
                    folder = Path(tempfile.mkdtemp(dir=work, prefix="run-"))
                    with db:
                        run = db.execute("INSERT INTO runs(test,attempt,folder,status) "
                                         "VALUES(?,?,?,'running')", (key, n, folder.name)).lastrowid
                    future = pool.submit(attempt, work, manifest, ebin, folder, key, timeout)
                    pending.append((run, key, n, folder, future))
                run, key, n, folder, future = pending.popleft()
                try:
                    elapsed, result = future.result()
                    plan.verify_build(work, manifest)
                    ids = index.accept(db, ids, run, elapsed, result)
                    status = "ok"
                except Exception as exc:
                    if isinstance(exc, profiles.Skipped):
                        status = "skipped"
                    elif isinstance(exc, subprocess.TimeoutExpired):
                        status = "timeout"
                    else:
                        status = "failed"
                    with db:
                        db.execute("UPDATE runs SET status=?,reason=? WHERE id=?",
                                   (status, repr(exc), run))
                    todo.append((key, n))
                    print(folder.name, repr(exc), flush=True)
                print(key or "idle", n, status, flush=True)
        if not todo:
            return
    raise RuntimeError(f"{len(todo)} incomplete measurements. Inspect runs and resume.")


def partition(keys, shard):
    if not shard:
        return keys
    first, count = map(int, shard.split("/"))
    if not 1 <= first <= count <= len(keys):
        raise ValueError("Expected SHARD=i/n with 1 <= i <= n <= selected cases")
    return sorted(keys)[first-1::count]


def run(work, env, jobs):
    with (work / "campaign.lock").open("a") as lock, closing(
            sqlite3.connect(work / "index.sqlite")) as db:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        ebin = Path(tempfile.mkdtemp(dir=work, prefix="inputs-"))
        manifest, catalog = plan.prepare(work, ebin)
        keys = index.select(catalog, env.get("TEST"), env.get("SUITE"), env.get("ALL") == "1")
        if env.get("SHARD"):
            if env.get("ALL") != "1":
                raise ValueError("Sharding requires ALL=1")
            keys = partition(keys, env["SHARD"])
            manifest.update(shard=env["SHARD"], assigned=len(keys))
        if env.get("PLAN_SHA256") and env["PLAN_SHA256"] != manifest["classification"]:
            raise ValueError("Classification changed")
        (ebin / "assigned.json").write_text(json.dumps([json.loads(k) for k in keys]) + "\n")
        print(json.dumps(dict(inputs=ebin.name, assigned=len(keys))), flush=True)
        campaign(db, work, manifest, catalog, ebin, keys, jobs,
                 int(env.get("TIMEOUT") or 0), int(env.get("RETRIES") or 0))
        print(json.dumps(index.summary(db)))


def main(action, env=os.environ):
    if not env.get("WORK"):
        raise ValueError("Set WORK to a dedicated measurement directory")
    work = Path(env["WORK"]).resolve()
    jobs = int(env.get("JOBS") or 1)
    if jobs < 1 or int(env.get("RETRIES") or 0) < 0 or int(env.get("TIMEOUT") or 180) < 1:
        raise ValueError("Invalid JOBS, RETRIES or TIMEOUT")
    if action == "build":
        build.build(work, env.get("OTP_REV") or "HEAD", jobs)
    elif action == "run":
        run(work, env, jobs)
    elif action == "classify":
        ebin = Path(tempfile.mkdtemp(dir=work, prefix="inputs-"))
        manifest, catalog = plan.prepare(work, ebin)
        print(json.dumps(dict(inputs=ebin.name, sha256=manifest["classification"],
                              dispositions=Counter(row[1] for row in catalog))))
    elif action == "query":
        with closing(sqlite3.connect((work / "index.sqlite").as_uri() + "?mode=ro", uri=True)) as db:
            for row in index.query(db, env.get("TEST"), env.get("FUNCTION"), env.get("SOURCE"),
                                   env.get("VIEW") or "raw", env.get("GAPS") == "1"):
                print(json.dumps(row))
    else:
        raise ValueError("Expected build, classify, run or query")
