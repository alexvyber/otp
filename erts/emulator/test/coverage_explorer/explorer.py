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
"""Read the native coverage index without changing the campaign or its schema."""

from collections import Counter, defaultdict
from contextlib import closing
from dataclasses import dataclass
from functools import cached_property, lru_cache
import json
from pathlib import Path
import sqlite3
import threading

MODES = ("raw", "repeatable", "filtered")


@dataclass(frozen=True, slots=True)
class Point:
    id: int
    owner: str
    symbol: str
    start: int
    start_col: int
    end: int
    end_col: int
    ordinal: int
    side: str
    source: str
    line: int
    col: int
    last: int
    last_col: int
    file_id: int
    expansion: int

    def identity(self):
        # IDs are local to one build. Keep distinct macro expansions and
        # conditions sharing a line separate, even in reverse lookups.
        return (self.owner, self.symbol, self.start, self.start_col, self.end,
                self.end_col, self.ordinal, self.source, self.line, self.col,
                self.last, self.last_col, self.file_id, self.expansion)


def counts(sites, masks):
    entries = branches = functions = outcomes = solo = 0
    for p in sites:
        n = masks[p.id].bit_count()
        if p.side == "entry":
            entries += 1
            functions += n > 0
        else:
            branches += 1
            outcomes += n > 0
        solo += n == 1
    return dict(entries=entries, branches=branches, functions=functions,
                outcomes=outcomes, solo=solo)


def positions(bits):
    while bits:
        low = bits & -bits
        yield low.bit_length() - 1
        bits ^= low


def positive(params, field, default=0):
    value = int(params.get(field, default))
    if value < 0:
        raise ValueError(field)
    return value


class Campaign:
    def __init__(self, path):
        self.path = path
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("BEGIN")
            row, = db.execute("SELECT manifest FROM build")
            info = json.loads(row[0])
            self.build = dict(commit=info["commit"], sha=info["sha256"],
                              runtime=info["runtime"], platform=info["platform"],
                              compiler=info["tools"]["clang"].splitlines()[0])
            self.cases = {}
            self.keys = {}
            # Group the case list by measurement status without inferring
            # that an unmeasured test reached zero sites.
            for i, (key, kind, specs) in enumerate(db.execute(
                    "SELECT id,disposition,selections FROM cases ORDER BY id")):
                self.keys[key] = i
                self.cases[i] = dict(id=i, key=json.loads(key), kind=kind,
                                     specs=json.loads(specs), attempts=[], ok=0)
            self.status = Counter()
            self.hits = {}
            runs = {}
            for run, key, attempt, status, ms in db.execute(
                    "SELECT id,test,attempt,status,elapsed_ms FROM runs ORDER BY id"):
                self.status[status] += 1
                case = self.keys[key] if key is not None else -1
                if case != -1:
                    self.cases[case]["attempts"].append([attempt, status, ms])
                    self.cases[case]["ok"] += status == "ok"
                if status == "ok":
                    if attempt not in (1, 2) or (case, attempt) in self.hits:
                        raise ValueError("Invalid successful attempt")
                    runs[run] = self.hits[case, attempt] = {}
            rows = db.execute("""SELECT id,owner,symbol,start_line,start_col,end_line,end_col,
                                 ordinal,side,source,line,col,last_line,last_col,file_id,expansion
                                 FROM points ORDER BY id""")
            self.points = {r[0]: Point(*r) for r in rows}
            for run, point, n in db.execute("SELECT run,point,count FROM hits"):
                if run in runs:
                    runs[run][point] = n
        self.measured = [i for i, case in self.cases.items() if case["ok"]]
        self.controls = sum((-1, i) in self.hits for i in (1, 2))
        self.files = defaultdict(list)
        self.conditions = defaultdict(list)
        for p in self.points.values():
            self.files[p.source].append(p)
            self.conditions[p.identity()].append(p)
        self.views = {mode: View(self, mode) for mode in MODES}

    def raw(self, case, point):
        # null means missing evidence. Zero is a measured absence.
        return [self.hits[case, i].get(point, 0) if (case, i) in self.hits else None
                for i in (1, 2)]

    def source(self, name):
        if name not in self.files or not name.startswith("erts/"):
            raise KeyError(name)
        root = (self.path.parent / "otp").resolve()
        source = (root / name).resolve()
        if not source.is_relative_to(root) or not source.is_file():
            raise FileNotFoundError(name)
        return source.read_text(encoding="utf-8", errors="replace")


class View:
    def __init__(self, campaign, mode):
        self.c = campaign
        self.mode = mode
        self.eligible = [i for i in campaign.measured if mode == "raw" or campaign.cases[i]["ok"] == 2]
        self.masks = dict.fromkeys(campaign.points, 0)
        self.totals = {}
        idle = campaign.hits.get((-1, 1), {}).keys() | campaign.hits.get((-1, 2), {}).keys()
        for bit, case in enumerate(campaign.measured):
            a = campaign.hits.get((case, 1), {}).keys()
            b = campaign.hits.get((case, 2), {}).keys()
            sites = a | b if mode == "raw" else a & b
            if mode == "filtered":
                sites = sites - idle if campaign.controls == 2 else set()
            functions = 0
            for point in sites:
                self.masks[point] |= 1 << bit
                functions += campaign.points[point].side == "entry"
            if mode == "raw" or campaign.cases[case]["ok"] == 2:
                self.totals[case] = dict(functions=functions, outcomes=len(sites) - functions)

    @cached_property
    def report(self):
        c = self.c
        cases = [dict(case, **self.totals.get(i, {})) for i, case in c.cases.items()]
        files = [dict(name=f, **counts(ps, self.masks)) for f, ps in sorted(c.files.items())]
        return dict(build=c.build, cases=cases, files=files, controls=c.controls,
                    measured=len(c.measured), complete=sum(t["ok"] == 2 for t in cases),
                    statuses=c.status, owners=len({p.owner for p in c.points.values()}),
                    **counts(c.points.values(), self.masks))

    def point(self, p):
        return dict(id=p.id, source=p.source, line=p.line, col=p.col, side=p.side,
                    symbol=p.symbol, owner=p.owner, start=p.start,
                    ordinal=p.ordinal, expansion=p.expansion, fileId=p.file_id,
                    last=p.last, lastCol=p.last_col,
                    tests=self.masks[p.id].bit_count())

    def detail(self, point):
        c = self.c
        site = c.points[point]
        related = c.conditions[site.identity()]
        return [dict(self.point(p), idle=c.raw(-1, p.id),
                     hits=[dict(case=i, runs=c.raw(i, p.id),
                                included=bool(self.masks[p.id] & (1 << bit)))
                           for bit, i in enumerate(c.measured)])
                for p in sorted(related, key=lambda x: x.side == "false")]

    def locations(self, args):
        state, kind = args.get("state", "all"), args.get("kind", "all")
        text = args.get("q", "").strip().casefold()
        # A query for file.c:12 must not match file.c:120.
        _, colon, line = text.rpartition(":")
        if colon and line.isdigit():
            text += " "
        file = args.get("file")
        start = positive(args, "offset")
        bit = None
        if "case" in args:
            bit = 1 << self.c.measured.index(positive(args, "case"))
        result = []
        sites = self.c.files.get(file, []) if file else self.c.points.values()
        for p in sites:
            mask = self.masks[p.id]
            if bit is not None and not mask & bit:
                continue
            if state == "gap" and mask or state == "solo" and mask.bit_count() != 1:
                continue
            if kind != "all" and p.side != kind and not (kind == "branch" and p.side != "entry"):
                continue
            if text and text not in f"{p.source}:{p.line} {p.symbol} {p.owner}".casefold():
                continue
            result.append(p)
        result.sort(key=lambda p: (p.source, p.line, p.col, p.id))
        return dict(total=len(result), rows=[self.point(p) for p in result[start:start+40]])

    def matrix(self, args):
        metric = args.get("metric", "branch")
        level = args.get("level", "file")
        text = args.get("q", "").casefold()
        groups = defaultdict(list)
        for p in self.c.points.values():
            if (p.side == "entry") != (metric == "entry"):
                continue
            label = {"file": p.owner, "function": f"{p.owner}:{p.start} {p.symbol}",
                     "area": "/".join(p.owner.split("/")[:3])}[level]
            if text in label.casefold():
                groups[label].append(p)
        keys = sorted(groups, key=lambda key: (-sum(bool(self.masks[p.id])
                                                     for p in groups[key]), key))
        start = positive(args, "offset")
        columns = []
        indices = [i for i, case in enumerate(self.c.measured) if case in self.totals]
        for label in keys[start:start+10]:
            hits = [0] * len(self.c.measured)
            links = [None] * len(hits)
            for p in groups[label]:
                for bit in positions(self.masks[p.id]):
                    hits[bit] += 1
                    links[bit] = links[bit] or p.id
            columns.append(dict(label=label, total=len(groups[label]),
                                hits=[hits[i] for i in indices], links=[links[i] for i in indices]))
        return dict(total=len(groups), tests=self.eligible, columns=columns)

    def compare(self, previous):
        for view in (self, previous):
            if not view.eligible or (view.mode == "filtered" and view.c.controls != 2):
                raise ValueError("Missing comparison evidence")

        def by_site(view):
            return {(p.identity(), p.side): bool(view.masks[p.id])
                    for p in view.c.points.values()}
        a, b = by_site(previous), by_site(self)
        shared = a.keys() & b.keys()
        return dict(shared=len(shared), added=len(b)-len(shared), removed=len(a)-len(shared),
                    gained=sum(b[k] and not a[k] for k in shared),
                    lost=sum(a[k] and not b[k] for k in shared),
                    previous=counts(previous.c.points.values(), previous.masks),
                    previousTests=len(previous.c.measured))


class Explorer:
    def __init__(self, root):
        self.root = root.resolve()
        self.lock = threading.Lock()
        self.load = lru_cache(maxsize=2)(lambda path, stamp: Campaign(path))

    def discover(self):
        paths = [self.root / "index.sqlite", *sorted(self.root.glob("*/index.sqlite"))]
        return {p.parent.name: p for p in paths if p.is_file()
                and p.resolve().is_relative_to(self.root)}

    def api(self, endpoint, args):
        paths = self.discover()
        if endpoint == "campaigns":
            return list(paths)

        def get(name):
            path = paths[name]
            stat = path.stat()
            with self.lock:
                campaign = self.load(path, (stat.st_ino, stat.st_mtime_ns, stat.st_size))
            return campaign.views[args.get("mode", "raw")]

        view = get(args["build"])
        if endpoint == "report":
            return view.report
        if endpoint == "compare":
            return view.compare(get(args["previous"]))
        if endpoint == "source":
            name = args["file"]
            return dict(text=view.c.source(name),
                        points=[view.point(p) for p in view.c.files[name]])
        if endpoint == "detail":
            return view.detail(positive(args, "point"))
        if endpoint == "locations":
            return view.locations(args)
        if endpoint == "matrix":
            return view.matrix(args)
        raise KeyError(endpoint)
