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
import { createRoot } from "react-dom/client";
import { useEffect, useMemo, useState } from "react";
import {
  Activity,
  ArrowRight,
  ChevronRight,
  CircleDashed,
  CodeXml,
  Cpu,
  Database,
  FlaskConical,
  GitBranch,
  Grid3X3,
  LayoutDashboard,
  LockKeyhole,
  RefreshCw,
} from "lucide-react";
import {
  basename,
  evidence,
  link,
  modes,
  nameOf,
  num,
  pct,
  rank,
  unique,
  type Point,
  route,
  views,
  type Comparison,
  type Mode,
  type Report,
} from "./model";
import { api, useData, useDelay, Find, Locations, Pages, Wait, type Ctx } from "./ui";
import { Matrix } from "./matrix";
import { Source } from "./source";
import "@fontsource-variable/inter/index.css";
import "./style.css";

const icons = [LayoutDashboard, CodeXml, FlaskConical, Grid3X3, CircleDashed];
function App() {
  const [hash, setHash] = useState(location.hash);
  const [refresh, update] = useState(0);
  const { page, mode, args } = route(hash);
  const builds = useData<string[]>("/api/campaigns", refresh);
  const names = builds.value ?? [];
  const build = args.get("build") || names[0];
  const base = { build, mode };
  const { value: data, error } = useData<Report>(build ? api("report", base) : "", refresh);
  const go: Ctx["go"] = (to, opts = {}) => {
    location.hash = link(to, { ...base, ...opts });
  };
  const [compare, setCompare] = useState("");
  useEffect(() => {
    const nav = () => {
      setHash(location.hash);
      window.scrollTo(0, 0);
    };
    const reload = () => update((n) => n + 1);
    const timer = setInterval(reload, 60000);
    window.addEventListener("hashchange", nav);
    return () => {
      clearInterval(timer);
      window.removeEventListener("hashchange", nav);
    };
  }, []);
  const ctx = data ? { data, base, args, go, refresh } : null;
  const problem = data && evidence(mode, data);
  return (
    <div className="shell">
      <aside className="side">
        <div className="brand">
          <svg viewBox="0 0 34 34" width="32" height="32" aria-hidden="true">
            <path d="M3 9 17 2 31 9 17 16Z" fill="#67e5c4" />
            <path d="m3 14 14 7 14-7v5l-14 7-14-7Z" fill="#40bbac" />
            <path d="m3 22 14 7 14-7v4l-14 7-14-7Z" fill="#2a887f" />
          </svg>
          <div>
            BEAM<span>Coverage explorer</span>
          </div>
        </div>
        <div className="side-title">Workspace</div>
        <nav>
          {views.map((view, i) => {
            const Icon = icons[i];
            return (
              <a
                key={view}
                aria-current={page === view ? "page" : undefined}
                href={link(view, build ? base : { mode })}
              >
                <Icon size={17} />
                {view}
              </a>
            );
          })}
        </nav>
        <div className="side-info">
          <div className="side-title">Measured build</div>
          {data && (
            <>
              <b>
                OTP {data.build.runtime.otp} · {data.build.runtime.flavor.toUpperCase()}
              </b>
              <span>ERTS {data.build.runtime.erts}</span>
              <span>
                <GitBranch size={13} />
                {data.build.commit.slice(0, 10)}
              </span>
              {data.build.members ? (
                <span>{Object.keys(data.build.members).length} campaigns</span>
              ) : (
                <span title={data.build.platform}>
                  {data.build.platform.split("-")[0]} ·{" "}
                  {data.build.platform.includes("x86_64") ? "x86-64" : data.build.platform}
                </span>
              )}
            </>
          )}
          <div className="readonly">
            <LockKeyhole size={13} />
            Read-only connection
          </div>
        </div>
      </aside>
      <div className="space">
        <header>
          <div className="toolbar">
            <Database size={16} />
            <select
              aria-label="Campaign"
              className="build"
              value={build ?? ""}
              onChange={(e) => {
                setCompare("");
                go("Overview", { build: e.target.value });
              }}
            >
              {names.map((n) => (
                <option key={n}>{n}</option>
              ))}
            </select>
            <button
              aria-label="Refresh campaigns"
              title="Refresh campaigns"
              className="square"
              onClick={() => update((n) => n + 1)}
            >
              <RefreshCw size={15} />
            </button>
          </div>
          <div className="segment" aria-label="Evidence">
            {(Object.keys(modes) as Mode[]).map((m) => (
              <button
                key={m}
                aria-pressed={mode === m}
                onClick={() => go(page, { ...Object.fromEntries(args), mode: m })}
              >
                {modes[m]}
              </button>
            ))}
          </div>
        </header>
        <main>
          <div className="page-title">
            <div>
              <h1>
                {page === "Overview"
                  ? "Coverage overview"
                  : page === "Matrix"
                    ? "Coverage matrix"
                    : page === "Gaps"
                      ? "Coverage gaps"
                      : page === "Source"
                        ? "Source explorer"
                        : "Test explorer"}
              </h1>
              <p>
                {mode === "raw"
                  ? "Observed at least once in either successful attempt."
                  : mode === "repeatable"
                    ? "Observed in both successful attempts of a test."
                    : "Observed in both attempts and absent from that campaign’s idle controls."}
              </p>
            </div>
            {page === "Overview" && (
              <select
                aria-label="Compare with"
                disabled={names.length < 2}
                value={compare}
                onChange={(e) => setCompare(e.target.value)}
              >
                <option value="">
                  {names.length < 2 ? "No second campaign" : "Compare with…"}
                </option>
                {names
                  .filter((n) => n !== build)
                  .map((n) => (
                    <option key={n}>{n}</option>
                  ))}
              </select>
            )}
          </div>
          {builds.value && !names.length ? (
            <Wait error="No campaign indexes found." />
          ) : !ctx ? (
            <Wait error={error || builds.error} />
          ) : problem && !(page === "Tests" && mode === "raw") ? (
            <Wait error={problem} />
          ) : (
            <div
              key={build + page + (page === "Source" || page === "Tests" ? "" : args.toString())}
            >
              {page === "Overview" && (
                <Overview {...ctx} previous={compare === build ? "" : compare} />
              )}
              {page === "Source" && <Source {...ctx} />}
              {page === "Tests" && <Tests {...ctx} />}
              {page === "Matrix" && <Matrix {...ctx} />}
              {page === "Gaps" && <Gaps {...ctx} />}
            </div>
          )}
        </main>
      </div>
    </div>
  );
}

function Track({ value, max }: { value: number; max: number }) {
  return (
    <div className="track">
      <i style={{ width: max ? pct(value, max) : "0%" }} />
    </div>
  );
}
function Meter({
  label,
  value,
  max,
  tone,
  go,
}: {
  label: string;
  value: number;
  max: number;
  tone: string;
  go: () => void;
}) {
  return (
    <button className={"panel meter " + tone} onClick={go}>
      <span className="between">
        {label}
        <ChevronRight size={15} />
      </span>
      <span className="metric">{pct(value, max)}</span>
      <Track value={value} max={max} />
      <span className="sub">
        <strong>{num(value)}</strong> of {num(max)}
      </span>
    </button>
  );
}
function Compare({ base, previous, refresh }: Ctx & { previous: string }) {
  const { value: v, error } = useData<Comparison>(api("compare", { ...base, previous }), refresh);
  return v ? (
    <div className="panel compare">
      <b>Compared with {previous}</b>
      <span>{num(v.shared)} matching sites</span>
      <strong className="gain">+{num(v.gained)} reached</strong>
      <strong className="loss">−{num(v.lost)} no longer reached</strong>
      <span>
        {num(v.added)} new · {num(v.removed)} removed
      </span>
      <p>
        Baseline scope · {num(v.previousTests)} measured tests · {num(v.previous.outcomes)} branch
        outcomes reached. Changes can reflect different test selections.
      </p>
    </div>
  ) : (
    <Wait error={error} />
  );
}
function Overview(ctx: Ctx & { previous: string }) {
  const { data: d, go, previous } = ctx;
  const files = [...d.files]
    .sort((a, b) => b.branches - b.outcomes - (a.branches - a.outcomes))
    .slice(0, 9);
  const [solo, setSolo] = useState(true);
  const tests = rank(
    d.cases.filter((c) => c.outcomes !== undefined),
    solo,
  ).slice(0, 12);
  const sameSuite = tests.every((t) => t.key[0] === tests[0].key[0]);
  const score = (c: (typeof tests)[number]) => (solo ? unique(c) : c.outcomes!);
  return (
    <>
      {previous && <Compare {...ctx} />}
      <div className="meters">
        <Meter
          tone="green"
          label="Branch outcomes"
          value={d.outcomes}
          max={d.branches}
          go={() => go("Gaps", { kind: "branch" })}
        />
        <Meter
          tone="blue"
          label="Function entries"
          value={d.functions}
          max={d.entries}
          go={() => go("Gaps", { kind: "entry" })}
        />
        <Meter
          tone="violet"
          label="Isolated tests complete"
          value={d.complete}
          max={d.isolated}
          go={() => go("Tests")}
        />
      </div>
      <div className="runline">
        <span>
          <Activity size={15} />
          {Object.entries(d.statuses)
            .map(([k, n]) => num(n) + " " + (k === "ok" ? "accepted" : k))
            .join(" · ")}{" "}
          runs
        </span>
        <span>{d.controls} idle controls</span>
        <span>{num(d.complete)} tests with both attempts</span>
        <span>
          {num(d.measured)} measured of {num(d.cases.length)} inventoried
        </span>
        <span>{num(d.solo)} sites unique to one test</span>
        <span>{num(d.owners)} implementation files</span>
      </div>
      <div className="overview">
        <section className="panel">
          <div className="section-title">
            <h2>Largest branch gaps</h2>
            <button className="textlink" onClick={() => go("Gaps", { kind: "branch" })}>
              All gaps <ArrowRight size={14} />
            </button>
          </div>
          <div className="file-grid captions">
            <span>Source</span>
            <span>Reached</span>
            <span>Missing</span>
          </div>
          {files.map((f) => (
            <button
              key={f.name}
              className="file-grid file-row"
              title={f.name}
              onClick={() => go("Source", { file: f.name })}
            >
              <code>{basename(f.name)}</code>
              <span className="progress">
                <Track value={f.outcomes} max={f.branches} />
                {pct(f.outcomes, f.branches)}
              </span>
              <b>{num(f.branches - f.outcomes)}</b>
            </button>
          ))}
        </section>
        <section className="panel">
          <div className="section-title">
            <select
              className="rank-select"
              aria-label="Rank tests by"
              value={solo ? "unique" : "outcomes"}
              onChange={(e) => setSolo(e.target.value === "unique")}
            >
              <option value="unique">Unique hits per test</option>
              <option value="outcomes">Outcomes by test</option>
            </select>
            <button
              className="textlink"
              onClick={() => go("Tests", { scope: solo ? "solo" : "all" })}
            >
              Tests <ArrowRight size={14} />
            </button>
          </div>
          <div className="between captions">
            <span>{sameSuite ? tests[0]?.key[0] : "Case"}</span>
            <span>{solo ? "Exclusive sites" : "Distinct"}</span>
          </div>
          {tests.map((c) => (
            <button
              className="ranking"
              key={c.id}
              title={nameOf(c)}
              onClick={() => go("Tests", { case: c.id, scope: solo ? "solo" : "all" })}
            >
              <code>{sameSuite ? c.key[2] : nameOf(c)}</code>
              <Track value={score(c)} max={score(tests[0])} />
              <b>{num(score(c))}</b>
            </button>
          ))}
        </section>
      </div>
      <div className="foot">
        <Cpu size={15} />
        {d.build.members ? (
          <>
            <b>Combined coverage</b>
            {Object.entries(d.build.members).map(([name, info]) => (
              <span key={name} title={info.compiler + " · " + info.platform}>
                {name} · {num(d.cases.filter((c) => c.campaign === name && c.ok === 2).length)}{" "}
                complete
                <code title={info.sha}> · {info.sha.slice(0, 10)}</code>
              </span>
            ))}
          </>
        ) : (
          <>
            {d.build.compiler} · {d.build.platform}
            <code title={d.build.sha!}>VM {d.build.sha!.slice(0, 12)}</code>
          </>
        )}
      </div>
    </>
  );
}

type Gap = Point & { missing: number; total: number; entryMissing: boolean };

function RankedGaps({ ctx, kind }: { ctx: Ctx; kind: string }) {
  const [offset, setOffset] = useState(0);
  const [filter, setFilter] = useState("");
  const q = useDelay(filter);
  const { value, error } = useData<{ rows: Gap[]; total: number }>(
    api("gaps", { ...ctx.base, kind, offset, q }),
    ctx.refresh,
  );
  return (
    <section className="panel">
      <div className="section-title">
        <h2>Functions by missing sites</h2>
      </div>
      <div className="filters">
        <Find
          label="Filter functions or files"
          value={filter}
          onChange={(v) => {
            setFilter(v);
            setOffset(0);
          }}
        />
        <select
          aria-label="Rank gaps by"
          value={kind}
          onChange={(e) => ctx.go("Gaps", { kind: e.target.value })}
        >
          <option value="all">All sites</option>
          <option value="branch">Branch outcomes</option>
          <option value="entry">Function entries</option>
        </select>
        <Pages step={40} total={value?.total ?? 0} offset={offset} move={setOffset} />
      </div>
      {!value ? (
        <Wait error={error} />
      ) : !value.total ? (
        <Wait error="No matching gaps." />
      ) : (
        <>
          <div className="gap-row captions">
            <span>Rank</span>
            <span>Native function</span>
            <span>Missing fraction</span>
            <span>Missing</span>
          </div>
          {value.rows.map((r, i) => (
            <button
              className="gap-row gap-item"
              key={r.id}
              onClick={() => ctx.go("Gaps", { kind, function: r.id, state: "gap" })}
            >
              <span>{num(offset + i + 1)}</span>
              <span>
                <code title={r.symbol}>{r.symbol}</code>
                <small title={r.owner}>
                  {basename(r.owner)}:{r.start}
                  {r.entryMissing && " · No entry hit"}
                </small>
              </span>
              <span className="progress">
                <Track value={r.missing} max={r.total} />
                {pct(r.missing, r.total)}
              </span>
              <b>
                {num(r.missing)} / {num(r.total)}
              </b>
            </button>
          ))}
        </>
      )}
    </section>
  );
}

function Gaps(ctx: Ctx) {
  const state = ctx.args.get("state") || "ranked";
  const kind = ctx.args.get("kind") || "all";
  const fn = ctx.args.get("function");
  const d = ctx.data;
  return (
    <>
      <div className="segment gap-switch">
        <button aria-pressed={state === "ranked"} onClick={() => ctx.go("Gaps", { kind })}>
          Ranked gaps
        </button>
        <button aria-pressed={state === "gap"} onClick={() => ctx.go("Gaps", { state: "gap" })}>
          No matching test · {num(d.branches + d.entries - d.functions - d.outcomes)}
        </button>
        <button aria-pressed={state === "solo"} onClick={() => ctx.go("Gaps", { state: "solo" })}>
          One test · {num(d.solo)}
        </button>
      </div>
      {fn && (
        <p className="focus-note">
          Showing gaps in one function. Select a site to inspect its source.
        </p>
      )}
      {state === "ranked" ? (
        <RankedGaps ctx={ctx} kind={kind} />
      ) : (
        <Locations ctx={ctx} state={state} initial={kind} functionId={fn ?? undefined} />
      )}
    </>
  );
}

function Tests(ctx: Ctx) {
  const [q, setQ] = useState("");
  const [offset, setOffset] = useState(0);
  const cases = ctx.data.cases;
  const solo = ctx.args.get("scope") === "solo";
  const ordered = useMemo(() => rank(cases, solo), [cases, solo]);
  const list = ordered.filter((c) =>
    (nameOf(c) + " " + c.kind).toLowerCase().includes(q.toLowerCase()),
  );
  const selected = ctx.args.get("case");
  const c = selected === null ? ordered[0] : cases[Number(selected)];
  const ready = c && (ctx.base.mode === "raw" ? c.ok : c.ok === 2);
  return (
    <div className="split">
      <div className="panel inventory">
        <div className="segment scope">
          {["all", "solo"].map((scope) => (
            <button
              key={scope}
              aria-pressed={solo === (scope === "solo")}
              onClick={() => {
                setOffset(0);
                ctx.go("Tests", { scope, ...(c ? { case: c.id } : {}) });
              }}
            >
              {scope === "solo" ? "Unique hits" : "All hits"}
            </button>
          ))}
        </div>
        <Find
          label="Find a test or suite"
          value={q}
          onChange={(s) => {
            setQ(s);
            setOffset(0);
          }}
        />
        <Pages step={35} total={list.length} offset={offset} move={setOffset} />
        <div className="test-list">
          {list.slice(offset, offset + 35).map((test) => (
            <button
              key={test.id}
              aria-pressed={test === c}
              onClick={() => ctx.go("Tests", { case: test.id, scope: solo ? "solo" : "all" })}
            >
              <span>
                {[test.key[0], ...test.key[1]].join(" / ")} · {test.ok}/2 accepted
                {test.outcomes !== undefined && (
                  <span className="solo-total"> · {num(unique(test))} unique</span>
                )}
              </span>
              <code>
                {test.key[2]}
                {test.key[3] > 1 ? " #" + test.key[3] : ""}
              </code>
            </button>
          ))}
        </div>
      </div>
      {!c ? (
        <Wait error="Unknown test ID." />
      ) : (
        <div className="test-info">
          <section className="panel test-card">
            <h2>{nameOf(c)}</h2>
            <p>
              {c.kind} ·{" "}
              {ready
                ? num(c.functions!) + " functions · " + num(c.outcomes!) + " outcomes"
                : c.ok
                  ? "Missing second successful attempt"
                  : "No accepted measurements"}
            </p>
            {!!ready && (
              <div className="unique-count">
                <b>{num(c.uniqueFunctions!)} unique functions</b>
                <b>{num(c.uniqueOutcomes!)} unique branch outcomes</b>
                <span>Only this test reaches these sites in this view.</span>
              </div>
            )}
            {c.campaign && <p>Campaign · {c.campaign}</p>}
            <div className="attempts">
              {c.attempts.map(([i, status, ms], j) => (
                <span key={j}>
                  Run {i} · {status}
                  {ms === null ? "" : " · " + (ms / 1000).toFixed(2) + "s"}
                </span>
              ))}
            </div>
            {c.specs.map(([spec, skip]) => (
              <code key={spec}>
                {spec}
                {skip.length ? " · skipped by " + skip.join(", ") : ""}
              </code>
            ))}
          </section>
          {!!ready && (
            <Locations
              ctx={ctx}
              key={c.id + String(solo)}
              initial="all"
              state={solo ? "solo" : "all"}
              test={c.id}
            />
          )}
        </div>
      )}
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
