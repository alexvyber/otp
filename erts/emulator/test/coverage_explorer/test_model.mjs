/*
 * %CopyrightBegin%
 *
 * SPDX-License-Identifier: Apache-2.0
 *
 * Copyright 2026 alexvyber <95688435+alexvyber@users.noreply.github.com>
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 *
 * %CopyrightEnd%
 */
import test from "node:test";
import assert from "node:assert/strict";
import {
  basename,
  choose,
  count,
  evidence,
  groupLines,
  heat,
  lineState,
  link,
  nameOf,
  nextGap,
  num,
  pct,
  rank,
  route,
} from "./.test/model.js";

const one = { id: 1, line: 3, tests: 2 },
  two = { id: 2, line: 3, tests: 0 };
const three = { id: 3, line: 5, tests: 1 },
  four = { id: 4, line: 6, tests: 0 };
const points = [one, two, three, four];

test("Preserve measured zero, missing attempts, and zero denominators", () => {
  assert.equal(num(11000), "11,000");
  assert.equal(count(null), "—");
  assert.equal(count(0), "0");
  assert.equal(pct(1, 3), "33.3%");
  assert.equal(pct(0, 0), "—");
  assert.equal(basename("erts/foo.h"), "foo.h");
  assert.equal(basename("foo.c"), "foo.c");
});

test("Parse links with punctuation and safely default unknown routes or modes", () => {
  assert.equal(link("Overview"), "#overview?");
  const { page, mode, args } = route(
    link("Source", { file: "a ?&b.h", point: 3, mode: "filtered" }),
  );
  assert.equal(page, "Source");
  assert.equal(mode, "filtered");
  assert.equal(args.get("file"), "a ?&b.h");
  assert.equal(args.get("point"), "3");
  assert.equal(route("#unknown?mode=toString").mode, "raw");
  assert.equal(route("").page, "Overview");
});

test("Gate views by the evidence needed", () => {
  const data = { measured: 1, complete: 0, controls: 1, requiredControls: 2 };
  assert.match(evidence("filtered", { ...data, requiredControls: 6, controls: 4 }), /idle/);
  assert.equal(
    evidence("filtered", { ...data, requiredControls: 6, controls: 6, complete: 2 }),
    "",
  );
  assert.match(evidence("raw", { measured: 0 }), /accepted/);
  assert.equal(evidence("raw", data), "");
  assert.match(evidence("repeatable", data), /two successful/);
  assert.match(evidence("filtered", data), /idle/);
  assert.equal(evidence("filtered", { ...data, complete: 1, controls: 2 }), "");
});

test("Keep multiple sites on one line and distinguish partial coverage", () => {
  const grouped = groupLines(points);
  assert.deepEqual(grouped.get(3), [one, two]);
  assert.equal(lineState(grouped.get(3)), "partial");
  assert.equal(lineState(grouped.get(5)), "full");
  assert.equal(lineState(grouped.get(6)), "miss");
});

test("Prefer an explicit point, then a line gap, then any point on that line", () => {
  assert.equal(choose(points, 1, 6), one);
  assert.equal(choose(points, 0, 3), two);
  assert.equal(choose(points, 0, 5), three);
  assert.equal(choose(points, 0, 23), two);
  assert.equal(choose([one], 0, 23), one);
  assert.equal(choose([], 0, 23), undefined);
});

test("Cycle gaps in either direction and handle fully covered files", () => {
  assert.equal(nextGap(points, 1, -1), four);
  assert.equal(nextGap(points, 4, 1), two);
  assert.equal(nextGap(points, 2, 1), four);
  assert.equal(nextGap([one, three], 1, 1), undefined);
});

test("Rank by distinct outcomes and full Common Test identity, unmeasured last", () => {
  const a = { key: ["suite", ["g"], "case", 2], outcomes: 0 };
  const b = { key: ["suite", ["g"], "case", 1], outcomes: 0 };
  const c = { key: ["suite", [], "z", 1] };
  const d = { key: ["suite", [], "a", 1] };
  const cases = [a, c, d, b];
  assert.equal(nameOf(a), "suite:g:case #2");
  assert.deepEqual(rank(cases), [b, a, d, c]);
  assert.equal(cases[0], a);
  const x = { ...a, outcomes: 20, uniqueFunctions: 0, uniqueOutcomes: 1 };
  const y = { ...b, outcomes: 1, uniqueFunctions: 2, uniqueOutcomes: 0 };
  assert.deepEqual(rank([x, y, c], true), [y, x, c]);
  assert.deepEqual(rank([x, y, c]), [x, y, c]);
});

test("Scale matrix cells by reachable fraction", () => {
  assert.equal(heat(0, 0), 0);
  assert.equal(heat(1, 4), 0.55);
  assert.equal(heat(20, 20), 1);
});
