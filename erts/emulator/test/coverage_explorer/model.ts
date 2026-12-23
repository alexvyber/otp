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
export type Mode = "raw" | "repeatable" | "filtered";
export const modes: Record<Mode, string> = {
  raw: "Either run",
  repeatable: "Both runs",
  filtered: "Excluding idle",
};
export const views = ["Overview", "Source", "Tests", "Matrix", "Gaps"] as const;
export type Page = (typeof views)[number];
export type Params = Record<string, string | number>;
export type Case = {
  id: number;
  key: [string, string[], string, number];
  kind: string;
  ok: number;
  attempts: [number, string, number | null][];
  specs: [string, string[]][];
  functions?: number;
  outcomes?: number;
  campaign?: string;
  uniqueFunctions?: number;
  uniqueOutcomes?: number;
};
export type Stats = {
  entries: number;
  branches: number;
  functions: number;
  outcomes: number;
  solo: number;
};
export type SourceFile = Stats & { name: string };
export type Report = Stats & {
  measured: number;
  complete: number;
  owners: number;
  controls: number;
  requiredControls: number;
  isolated: number;
  statuses: Record<string, number>;
  cases: Case[];
  files: SourceFile[];
  build: {
    commit: string;
    sha: string | null;
    members?: Record<string, { sha: string; compiler: string; platform: string }>;
    runtime: { otp: string; erts: string; flavor: string };
    platform: string;
    compiler: string;
  };
};
export type Point = {
  id: number;
  source: string;
  line: number;
  col: number;
  side: string;
  symbol: string;
  ordinal: number;
  fileId: number;
  expansion: number;
  last: number;
  lastCol: number;
  owner: string;
  start: number;
  tests: number;
};
export type Detail = Point & {
  idle: (number | null)[];
  baselines: Record<string, (number | null)[]>;
  hits: { case: number; included: boolean; runs: (number | null)[] }[];
};
export type MatrixData = {
  tests: number[];
  total: number;
  columns: { label: string; total: number; hits: number[]; links: (number | null)[] }[];
};
export type Comparison = {
  previousTests: number;
  previous: Stats;
  gained: number;
  lost: number;
  added: number;
  removed: number;
  shared: number;
};

export const num = (n: number) => n.toLocaleString("en-US");
export const count = (n: number | null) => (n === null ? "—" : num(n));
export const pct = (n: number, d: number) => (d ? ((100 * n) / d).toFixed(1) + "%" : "—");
export const basename = (s: string) => s.slice(s.lastIndexOf("/") + 1);
export const nameOf = ({ key: [suite, path, name, index] }: Case) =>
  [suite, ...path, name].join(":") + (index > 1 ? " #" + index : "");
export const link = (page: Page, params: Params = {}) =>
  "#" +
  page.toLowerCase() +
  "?" +
  new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)])).toString();

export function route(hash: string) {
  const [path, query] = hash.slice(1).split("?");
  const page = views.find((v) => v.toLowerCase() === path) ?? "Overview";
  const args = new URLSearchParams(query);
  const candidate = args.get("mode") as Mode;
  const mode: Mode = Object.hasOwn(modes, candidate) ? candidate : "raw";
  return { page, mode, args };
}

export function evidence(mode: Mode, report: Report) {
  if (!report.measured) return "No accepted test runs yet.";
  if (mode === "filtered" && report.controls !== report.requiredControls)
    return "Each campaign needs two successful idle controls.";
  if (mode !== "raw" && !report.complete) return "No test has two successful attempts yet.";
  return "";
}

export function groupLines(points: Point[]) {
  const lines = new Map<number, Point[]>();
  for (const p of points) {
    const row = lines.get(p.line) ?? [];
    row.push(p);
    lines.set(p.line, row);
  }
  return lines;
}

export function lineState(row: Point[]) {
  return row.every((p) => p.tests > 0) ? "full" : row.some((p) => p.tests > 0) ? "partial" : "miss";
}

export function choose(points: Point[], id: number, line: number) {
  return (
    points.find((p) => p.id === id) ??
    points.find((p) => p.line === line && !p.tests) ??
    points.find((p) => p.line === line) ??
    points.find((p) => !p.tests) ??
    points[0]
  );
}

export function nextGap(points: Point[], id: number, step: number) {
  const start = points.findIndex((p) => p.id === id);
  for (let i = 1; i <= points.length; i++) {
    const p = points[(start + step * i + points.length) % points.length];
    if (!p.tests) return p;
  }
}

export function unique(c: Case) {
  return (c.uniqueFunctions ?? 0) + (c.uniqueOutcomes ?? 0);
}

export function rank(cases: Case[], solo = false) {
  return [...cases].sort(
    (a, b) =>
      (solo ? unique(b) - unique(a) : 0) ||
      (b.outcomes ?? -1) - (a.outcomes ?? -1) ||
      nameOf(a).localeCompare(nameOf(b)),
  );
}

export function heat(n: number, total: number) {
  return n ? 0.1 + 0.9 * Math.sqrt(n / total) : 0;
}
