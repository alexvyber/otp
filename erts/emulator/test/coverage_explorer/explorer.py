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
from dataclasses import dataclass, replace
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


def matches(point, kind):
    return kind in ("all", point.side) or (kind == "branch" and point.side != "entry")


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
            self.control_status = Counter()
            self.hits = {}
            runs = {}
            for run, key, attempt, status, ms in db.execute(
                    "SELECT id,test,attempt,status,elapsed_ms FROM runs ORDER BY id"):
                self.status[status] += 1
                case = self.keys[key] if key is not None else -1
                if case == -1:
                    self.control_status[status] += 1
                else:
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
        self.controls = sum((-1, i) in self.hits for i in (1, 2))
        self.required = 2
        self.idle = self.hits.get((-1, 1), {}).keys() | self.hits.get((-1, 2), {}).keys()
        self.finish()

    def finish(self):
        self.measured = [i for i, case in self.cases.items() if case["ok"]]
        self.files = defaultdict(list)
        self.conditions = defaultdict(list)
        for p in self.points.values():
            self.files[p.source].append(p)
            self.conditions[p.identity()].append(p)
        self.views = Views(self)

    def sites(self, case, mode):
        a = self.hits.get((case, 1), {}).keys()
        b = self.hits.get((case, 2), {}).keys()
        if mode == "raw":
            return a | b
        return (a & b) - self.idle if mode == "filtered" else a & b

    def baselines(self, point):
        return {}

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


class Combined(Campaign):
    """Union native sites without ever stitching together a pair of runs."""

    def __init__(self, members):
        self.members = members
        first = next(iter(members.values()))
        self.build = dict(first.build, sha=None, platform="Combined", compiler="",
                          members={name: c.build for name, c in members.items()})
        self.keys = first.keys
        self.cases = {}
        self.status = Counter()
        self.controls = sum(c.controls for c in members.values())
        self.required = 2 * len(members)
        self.points = {}
        self.local = {}
        self.global_ids = {}
        identities = {}
        next_id = max(first.points, default=0) + 1
        for name, c in members.items():
            if (c.keys != self.keys or c.build["commit"] != first.build["commit"]
                    or c.build["runtime"] != first.build["runtime"]):
                raise ValueError("Incompatible revision, runtime or test inventory")
            self.status.update(c.control_status)
            local = self.local[name] = {}
            global_ids = self.global_ids[name] = {}
            for p in c.points.values():
                key = (p.identity(), p.side)
                # Retain the first member's IDs for existing links.
                if key not in identities:
                    i = p.id if c is first else next_id
                    identities[key] = i
                    self.points[i] = replace(p, id=i)
                    if c is not first:
                        next_id += 1
                i = identities[key]
                if i in local:
                    raise ValueError("Duplicate native identity")
                local[i] = p.id
                global_ids[p.id] = i

        for i, original in first.cases.items():
            choices = []
            for name, c in members.items():
                case = c.cases[i]
                if case["kind"] != original["kind"] or case["specs"] != original["specs"]:
                    raise ValueError("Conflicting execution plans")
                choices.append((name, case))
            # Rechecks can supersede incomplete evidence on the same VM.
            # Ambiguous complete pairs and cross-build retries are errors.
            choices.sort(key=lambda pair: (pair[1]["ok"], bool(pair[1]["attempts"])), reverse=True)
            name, best = choices[0]
            for other, case in choices[1:]:
                if case["ok"] and (case["ok"] == best["ok"] or
                                   members[name].build["sha"] != members[other].build["sha"]):
                    raise ValueError("Overlapping measurements")
            self.cases[i] = dict(best, campaign=name if best["attempts"] else None)
            self.status.update(status for _, status, _ in best["attempts"])
        self.finish()

    def sites(self, case, mode):
        name = self.cases[case]["campaign"]
        return map(self.global_ids[name].__getitem__, self.members[name].sites(case, mode))

    def raw(self, case, point):
        if case == -1:
            return [None, None]
        name = self.cases[case]["campaign"]
        if point not in self.local[name]:
            return [None, None]
        return self.members[name].raw(case, self.local[name][point])

    def baselines(self, point):
        return {name: c.raw(-1, self.local[name][point]) for name, c in self.members.items()
                if point in self.local[name]}

    def source(self, name):
        for c in self.members.values():
            if name in c.files:
                return c.source(name)
        raise KeyError(name)


class Views:
    """Defer expensive per-test masks until a mode is requested."""

    def __init__(self, campaign):
        self.campaign = campaign
        self.lock = threading.Lock()
        self.cache = {}

    def __getitem__(self, mode):
        if mode not in MODES:
            raise KeyError(mode)
        with self.lock:
            if mode not in self.cache:
                self.cache[mode] = View(self.campaign, mode)
            return self.cache[mode]


class View:
    def __init__(self, campaign, mode):
        self.c = campaign
        self.mode = mode
        self.eligible = [i for i in campaign.measured if mode == "raw" or campaign.cases[i]["ok"] == 2]
        self.masks = dict.fromkeys(campaign.points, 0)
        self.totals = {}
        valid = mode != "filtered" or campaign.controls == campaign.required
        for bit, case in enumerate(campaign.measured):
            if mode != "raw" and campaign.cases[case]["ok"] != 2:
                continue
            functions = outcomes = 0
            mask = 1 << bit
            for point in campaign.sites(case, mode) if valid else ():
                self.masks[point] |= mask
                if campaign.points[point].side == "entry":
                    functions += 1
                else:
                    outcomes += 1
            self.totals[case] = dict(functions=functions, outcomes=outcomes,
                                     uniqueFunctions=0, uniqueOutcomes=0)
        # One bit per test identity, regardless of execution count or build.
        for point, mask in self.masks.items():
            if mask.bit_count() == 1:
                case = campaign.measured[mask.bit_length() - 1]
                field = "uniqueFunctions" if campaign.points[point].side == "entry" else "uniqueOutcomes"
                self.totals[case][field] += 1

    @cached_property
    def report(self):
        c = self.c
        cases = [dict(case, **self.totals.get(i, {})) for i, case in c.cases.items()]
        files = [dict(name=f, **counts(ps, self.masks)) for f, ps in sorted(c.files.items())]
        return dict(build=c.build, cases=cases, files=files, controls=c.controls,
                    requiredControls=c.required, isolated=sum(t["kind"] == "isolated" for t in cases),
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
        return [dict(self.point(p), idle=c.raw(-1, p.id), baselines=c.baselines(p.id),
                     hits=[dict(case=i, runs=c.raw(i, p.id),
                                included=bool(self.masks[p.id] & (1 << bit)))
                           for bit, i in enumerate(c.measured)])
                for p in sorted(related, key=lambda x: x.side == "false")]

    @cached_property
    def function_sites(self):
        groups = defaultdict(list)
        for p in self.c.points.values():
            groups[p.identity()[:6]].append(p)
        return groups

    def gaps(self, args):
        """Rank native functions by missing sites, then missing fraction."""
        start = positive(args, "offset")
        query = args.get("q", "").strip().casefold()
        kind = args.get("kind", "all")
        rows = []
        for sites in self.function_sites.values():
            p = sites[0]
            if query not in f"{p.owner}:{p.start} {p.symbol}".casefold():
                continue
            scope = [s for s in sites if matches(s, kind)]
            gaps = [s for s in scope if not self.masks[s.id]]
            if gaps:
                first = min(gaps, key=lambda s: (s.source, s.line, s.col, s.id))
                rows.append(dict(self.point(first), missing=len(gaps), total=len(scope),
                                 entryMissing=any(s.side == "entry" for s in gaps)))
        rows.sort(key=lambda r: (-r["missing"], r["total"], r["owner"], r["start"],
                                 r["symbol"], r["id"]))
        return dict(total=len(rows), rows=rows[start:start+40])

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
        if "function" in args:
            owner = self.c.points[positive(args, "function")].identity()[:6]
            sites = self.function_sites[owner]
        for p in sites:
            mask = self.masks[p.id]
            if bit is not None and not mask & bit:
                continue
            if state == "gap" and mask or state == "solo" and mask.bit_count() != 1:
                continue
            if not matches(p, kind):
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
            if not view.eligible or (view.mode == "filtered" and view.c.controls != view.c.required):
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
    def __init__(self, root, combine=()):
        self.root = root.resolve()
        self.lock = threading.Lock()
        self.groups = {}
        for spec in combine:
            name, _, value = spec.partition("=")
            members = value.split(",")
            if (not name or name in self.groups or name in self.discover() or "" in members
                    or len(members) < 2 or len(set(members)) != len(members)):
                raise ValueError("Expected distinct NAME=first,second[,more] campaigns")
            self.groups[name] = members
        size = len({m for group in self.groups.values() for m in group})
        self.load = lru_cache(maxsize=size + 2)(lambda path, stamp: Campaign(path))
        self.combine = lru_cache(maxsize=len(self.groups))(lambda items: Combined(dict(items)))

    def discover(self):
        paths = [self.root / "index.sqlite", *sorted(self.root.glob("*/index.sqlite"))]
        return {p.parent.name: p for p in paths if p.is_file()
                and p.resolve().is_relative_to(self.root)}

    def api(self, endpoint, args):
        paths = self.discover()
        if endpoint == "campaigns":
            return [*self.groups, *paths]

        def load(name):
            path = paths[name]
            stat = path.stat()
            return self.load(path, (stat.st_ino, stat.st_mtime_ns, stat.st_size))

        def get(name):
            with self.lock:
                if name in self.groups:
                    campaign = self.combine(tuple((m, load(m)) for m in self.groups[name]))
                else:
                    campaign = load(name)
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
        if endpoint == "gaps":
            return view.gaps(args)
        if endpoint == "matrix":
            return view.matrix(args)
        raise KeyError(endpoint)
