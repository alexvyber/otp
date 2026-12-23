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
"""A single build per SQLite database. Store positive hits and all possible sites."""

import json

SCHEMA = """
PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS build(id INTEGER PRIMARY KEY CHECK(id=1), manifest TEXT);
CREATE TABLE IF NOT EXISTS cases(id TEXT PRIMARY KEY, disposition TEXT, selections TEXT);
CREATE TABLE IF NOT EXISTS runs(
    id INTEGER PRIMARY KEY, test TEXT REFERENCES cases, attempt INTEGER, folder TEXT UNIQUE,
    status TEXT, pid INTEGER, elapsed_ms INTEGER, profile_sha256 TEXT, reason TEXT);
CREATE UNIQUE INDEX IF NOT EXISTS success ON runs(ifnull(test,''),attempt) WHERE status='ok';
CREATE TABLE IF NOT EXISTS points(
    id INTEGER PRIMARY KEY, owner TEXT, symbol TEXT, start_line INTEGER, start_col INTEGER,
    end_line INTEGER, end_col INTEGER, ordinal INTEGER, side TEXT, source TEXT,
    line INTEGER, col INTEGER, last_line INTEGER, last_col INTEGER,
    file_id INTEGER, expansion INTEGER);
CREATE TABLE IF NOT EXISTS hits(
    run INTEGER REFERENCES runs, point INTEGER REFERENCES points, count INTEGER CHECK(count>0),
    PRIMARY KEY(run,point)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS by_point ON hits(point);
CREATE VIEW IF NOT EXISTS raw AS
    SELECT r.test, r.attempt, h.point, h.count FROM hits h JOIN runs r ON r.id=h.run
    WHERE r.status='ok';
CREATE VIEW IF NOT EXISTS repeatable AS
    SELECT test,point FROM raw WHERE test IS NOT NULL GROUP BY test,point HAVING count(*)=2;
CREATE VIEW IF NOT EXISTS filtered AS
    SELECT * FROM repeatable
    WHERE (SELECT count(*) FROM runs WHERE test IS NULL AND status='ok')=2
    AND point NOT IN (SELECT point FROM raw WHERE test IS NULL);
"""


def initialize(db, manifest, catalog):
    db.executescript(SCHEMA)
    encoded = json.dumps(manifest, sort_keys=True)
    with db:
        db.execute("INSERT OR IGNORE INTO build VALUES(1,?)", (encoded,))
        if db.execute("SELECT manifest FROM build").fetchone()[0] != encoded:
            raise ValueError("Build or inventory mismatch. Choose a new WORK")
        db.executemany("INSERT OR IGNORE INTO cases VALUES(?,?,?)", catalog)
        if db.execute("SELECT * FROM cases ORDER BY id").fetchall() != catalog:
            raise ValueError("Execution plan changed")
        db.execute("UPDATE runs SET status='interrupted' WHERE status='running'")
    return {row[1:]: row[0] for row in db.execute("SELECT * FROM points")}


def accept(db, ids, run, elapsed, result):
    pid, sha, counters = result
    with db:
        if not ids:
            ids = {key: i for i, key in enumerate(sorted(counters), 1)}
            db.executemany("INSERT INTO points VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                           ((i, *key) for key, i in ids.items()))
        if ids.keys() != counters.keys():
            raise ValueError("Native counter set changed")
        db.executemany("INSERT INTO hits VALUES(?,?,?)",
                       ((run, ids[key], n) for key, n in counters.items() if n))
        db.execute("UPDATE runs SET status='ok',pid=?,elapsed_ms=?,profile_sha256=? WHERE id=?",
                   (pid, elapsed, sha, run))
    return ids


def select(catalog, test, suite, all_cases):
    if sum(map(bool, (test, suite, all_cases))) != 1:
        raise ValueError("Select exactly one of TEST, SUITE or ALL=1")
    keys = []
    for key, disposition, _ in catalog:
        mod, _, name, _ = json.loads(key)
        if all_cases or suite == mod or test == f"{mod}:{name}":
            if disposition == "isolated":
                keys.append(key)
            elif not all_cases:
                raise ValueError(f"{key} requires {disposition}")
    if not keys:
        raise ValueError("No matching isolated case")
    return keys


def summary(db):
    return dict(
        dispositions=dict(db.execute("SELECT disposition,count(*) FROM cases GROUP BY 1")),
        statuses=dict(db.execute("SELECT status,count(*) FROM runs GROUP BY 1")),
        measured=db.execute("SELECT count(DISTINCT test) FROM runs WHERE status='ok'").fetchone()[0],
        complete=db.execute("SELECT count(*) FROM (SELECT test FROM runs WHERE "
                            "status='ok' AND test IS NOT NULL GROUP BY test HAVING count(*)=2)"
                            ).fetchone()[0],
        points=dict(db.execute("SELECT side,count(*) FROM points GROUP BY 1")),
        hits=dict(db.execute("SELECT side,count(DISTINCT point) FROM raw JOIN points "
                             "ON point=id WHERE test IS NOT NULL GROUP BY 1")))


def query(db, test="", function="", source="", view="raw", gaps=False):
    if view not in ("raw", "repeatable", "filtered"):
        raise ValueError("Unknown coverage view")
    if not (test or function or source or gaps):
        yield summary(db)
        return
    if not db.execute("SELECT 1 FROM runs WHERE test IS NOT NULL AND status='ok'").fetchone():
        raise ValueError("No measured test")
    if gaps and (test or view != "raw"):
        raise ValueError("GAPS uses all successful test observations")
    where = []
    args = []
    if test:
        key, = select(db.execute("SELECT * FROM cases"), test, "", False)
        if not db.execute("SELECT 1 FROM runs WHERE test=? AND status='ok'", (key,)).fetchone():
            raise ValueError("Unmeasured test")
        where.append("h.test=?")
        args.append(key)
    if function:
        where.append("instr(p.symbol,?)>0")
        args.append(function)
    if source:
        path, line = source.rsplit(":", 1)
        where.append("(p.source=? OR substr(p.source,-length(?)-1)='/'||?) AND p.line=?")
        args.extend([path, path, path, int(line)])
    if gaps:
        where.append("h.point IS NULL")
    sql = (f"SELECT p.*,h.* FROM points p LEFT JOIN {view} h ON p.id=h.point "
           "AND h.test IS NOT NULL WHERE " + " AND ".join(where) + " ORDER BY p.id,h.test")
    cursor = db.execute(sql, args)
    columns = [d[0] for d in cursor.description]
    for row in cursor:
        record = dict(zip(columns, row))
        if record["test"] is not None:
            record["test"] = json.loads(record["test"])
        yield record
