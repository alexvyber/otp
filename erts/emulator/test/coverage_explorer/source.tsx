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
import { lazy, Suspense, useState, useMemo } from "react";
import { ArrowDown, ArrowRight, ArrowUp, Check, Search } from "lucide-react";
import { choose, count, nameOf, nextGap, type Detail, type Point } from "./model";
import { api, badge, useData, Locations, Wait, type Ctx } from "./ui";

const Editor = lazy(() => import("./editor"));
function Inspector({
  ctx,
  active,
  select,
  sites,
}: {
  ctx: Ctx;
  active: Point;
  select: (p: Point) => void;
  sites: Point[];
}) {
  const { value: v, error } = useData<Detail[]>(
    api("detail", { ...ctx.base, point: active.id }),
    ctx.refresh,
  );
  const p = v?.find((p) => p.id === active.id);
  const selected = ctx.args.get("case");
  const pinned = selected === null ? undefined : ctx.data.cases[Number(selected)];
  const baseline = (d: Detail) =>
    pinned?.campaign ? (d.baselines[pinned.campaign] ?? [null, null]) : d.idle;
  return (
    <section className="panel inspector">
      <div className="inspector-head">
        <div className="between">
          <h2>Line {active.line}</h2>
          <code>Col {active.col}</code>
        </div>
        <select
          aria-label="Site on this line"
          value={active.id}
          onChange={(e) => select(sites.find((s) => s.id === Number(e.target.value))!)}
        >
          {sites.map((s) => (
            <option key={s.id} value={s.id}>
              :{s.col} · {s.symbol} · {s.side} · #{s.id}
            </option>
          ))}
        </select>
        <p>
          Defined in {active.owner}:{active.start}
        </p>
        {active.side !== "entry" && (
          <p title={"LLVM file ID " + active.fileId}>
            Branch {active.ordinal} · {active.line}:{active.col}–{active.last}:{active.lastCol} ·
            expansion {active.expansion}
          </p>
        )}
      </div>
      {!p ? (
        <Wait error={error} />
      ) : (
        <>
          <div className="outcomes">
            {v!.map((d) => (
              <button key={d.id} aria-pressed={d.id === active.id} onClick={() => select(d)}>
                {badge(d)} <b>{d.tests}</b> {d.tests === 1 ? "test" : "tests"}
              </button>
            ))}
          </div>
          {pinned?.ok ? (
            <div className="pair">
              <b>{nameOf(pinned)}</b>
              {pinned.campaign && <p>{pinned.campaign}</p>}
              <table aria-label="Raw counts by outcome">
                <thead>
                  <tr>
                    <th>Observation</th>
                    {v!.map((d) => (
                      <th key={d.id}>{d.side}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {[0, 1].map((i) => (
                    <tr key={i}>
                      <td>Run {i + 1}</td>
                      {v!.map((d) => (
                        <td key={d.id}>
                          {count(d.hits.find((h) => h.case === pinned.id)?.runs[i] ?? null)}
                        </td>
                      ))}
                    </tr>
                  ))}
                  {[0, 1].map((i) => (
                    <tr key={i}>
                      <td>Idle {i + 1}</td>
                      {v!.map((d) => (
                        <td key={d.id}>{count(baseline(d)[i])}</td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
          <div className="hit-grid captions">
            <span>Raw hits</span>
            <span>Run 1</span>
            <span>Run 2</span>
          </div>
          {Object.entries(ctx.data.build.members ? p.baselines : { controls: p.idle }).map(
            ([name, runs]) => (
              <div className="hit-grid idle" key={name}>
                <span>Idle {name}</span>
                {runs.map((n, i) => (
                  <span key={i}>{count(n)}</span>
                ))}
              </div>
            ),
          )}
          <div className="hit-list">
            {[...p.hits]
              .sort((a, b) => Number(b.included) - Number(a.included))
              .map((h) => {
                const c = ctx.data.cases[h.case];
                return (
                  <button
                    key={h.case}
                    className={"hit-grid" + (h.included ? " included" : "")}
                    aria-current={String(h.case) === selected ? "true" : undefined}
                    title={nameOf(c)}
                    onClick={() => ctx.go("Tests", { case: c.id })}
                  >
                    <code>
                      {h.included ? (
                        <Check size={13} aria-label="Included" />
                      ) : (
                        <span className="placeholder" />
                      )}
                      {ctx.data.build.members ? nameOf(c) : c.key[2]}
                    </code>
                    {h.runs.map((n, i) => (
                      <span key={i}>{count(n)}</span>
                    ))}
                  </button>
                );
              })}
          </div>
          <p className="key">
            <Check size={13} /> Matches this mode · — missing run or absent site
          </p>
        </>
      )}
    </section>
  );
}

export function Source(ctx: Ctx) {
  const { data, go, args, base, refresh } = ctx;
  const id = Number(args.get("point"));
  const fileParam = args.get("file");
  const lookup = useData<Detail[]>(
    id && !fileParam ? api("detail", { ...base, point: id }) : "",
    refresh,
  );
  const preferred = "erts/emulator/beam/erl_gc.c";
  const file =
    fileParam ||
    (id
      ? lookup.value?.[0]?.source
      : data.files.find((f) => f.name === preferred)?.name || data.files[0]?.name);
  const { value: v, error } = useData<{ text: string; points: Point[] }>(
    file ? api("source", { ...base, file }) : "",
    refresh,
  );
  const [line, setLine] = useState("");
  const [search, setSearch] = useState(false);
  const [message, setMessage] = useState("");
  const points = useMemo(
    () => (v ? [...v.points].sort((a, b) => a.line - b.line || a.col - b.col || a.id - b.id) : []),
    [v],
  );
  const active = choose(
    points,
    id,
    Number(args.get("line")) || (!fileParam && file === preferred ? 364 : 0),
  );
  const select = (p: Point) => {
    setSearch(false);
    setMessage("");
    setLine("");
    go("Source", {
      file: p.source,
      point: p.id,
      ...(args.has("case") ? { case: args.get("case")! } : {}),
    });
  };
  const jump = (n: number) => {
    const p = points.find((p) => p.line === n);
    if (p) select(p);
    else setMessage("No indexed site on line " + n);
  };
  const move = (step: number) => {
    const next = nextGap(points, active.id, step);
    if (next) select(next);
    else setMessage("No uncovered sites in this file");
  };
  return (
    <>
      <div className="panel filters source-tools">
        <button className="textlink" aria-expanded={search} onClick={() => setSearch(!search)}>
          <Search size={16} /> Find sites
        </button>
        <select
          aria-label="Source file"
          value={file || ""}
          onChange={(e) => {
            setLine("");
            setMessage("");
            setSearch(false);
            go("Source", { file: e.target.value });
          }}
        >
          {data.files.map((f) => (
            <option key={f.name}>{f.name}</option>
          ))}
        </select>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            jump(Number(line));
          }}
        >
          <input
            aria-label="Line number"
            type="number"
            min="1"
            required
            placeholder="Line"
            value={line}
            onChange={(e) => setLine(e.target.value)}
          />
          <button className="square" aria-label="Go to line">
            <ArrowRight size={14} />
          </button>
        </form>
        <button
          disabled={!active}
          className="square"
          aria-label="Previous gap"
          onClick={() => move(-1)}
        >
          <ArrowUp size={15} />
        </button>
        <button disabled={!active} className="square" aria-label="Next gap" onClick={() => move(1)}>
          <ArrowDown size={15} />
        </button>
        <span>Gap</span>
      </div>
      {message && <p role="status">{message}</p>}
      {search ? (
        <Locations ctx={ctx} initial="all" state="all" onSelect={select} />
      ) : !v || !active || (id && active.id !== id) ? (
        <Wait error={error || lookup.error || (v ? "Unknown point in this file." : undefined)} />
      ) : (
        <div className="source-split">
          <section className="panel code">
            <div className="legend">
              <span>All reached</span>
              <span>Partial</span>
              <span>Unreached</span>
            </div>
            <Suspense fallback={<Wait />}>
              <Editor text={v.text} points={points} active={active} onLine={jump} />
            </Suspense>
          </section>
          <Inspector
            ctx={ctx}
            active={active}
            select={select}
            sites={points.filter((p) => p.line === active.line)}
          />
        </div>
      )}
    </>
  );
}
