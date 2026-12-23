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
import { useState, useEffect } from "react";
import { ArrowLeft, ArrowRight, Search, X } from "lucide-react";
import { basename, num, type Mode, type Page, type Params, type Point, type Report } from "./model";

export const api = (name: string, params: Params) =>
  "/api/" +
  name +
  "?" +
  new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)]));

export function useData<T>(url: string, refresh = 0) {
  const [state, set] = useState<{ url: string; value?: T; error?: string }>({ url: "" });
  useEffect(() => {
    if (!url) return;
    const controller = new AbortController();
    fetch(url, { signal: controller.signal })
      .then(async (res) => {
        if (!res.ok) throw Error("Coverage data unavailable for this selection.");
        return res.json();
      })
      .then((value) => {
        if (!controller.signal.aborted) set({ url, value });
      })
      .catch((e) => {
        if (!controller.signal.aborted) set({ url, error: e.message });
      });
    return () => controller.abort();
  }, [url, refresh]);
  return state.url === url ? state : { url };
}

export function Wait({ error }: { error?: string }) {
  return (
    <div className="waiting" role="status">
      {error || "Loading coverage…"}
    </div>
  );
}

export type Ctx = {
  data: Report;
  base: { build: string; mode: Mode };
  args: URLSearchParams;
  go: (page: Page, opts?: Params) => void;
  refresh: number;
};

export function Find({
  value,
  onChange,
  label,
}: {
  value: string;
  onChange: (s: string) => void;
  label: string;
}) {
  return (
    <label className="find">
      <Search size={16} />
      <input
        aria-label={label}
        placeholder={label}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
      {value && (
        <button aria-label="Clear" onClick={() => onChange("")}>
          <X size={15} />
        </button>
      )}
    </label>
  );
}
export function Pages({
  offset,
  step,
  total,
  move,
}: {
  offset: number;
  step: number;
  total: number;
  move: (n: number) => void;
}) {
  return (
    <div className="pages">
      <span>
        {total ? num(offset + 1) + "–" + num(Math.min(total, offset + step)) : "0"} of {num(total)}
      </span>
      <button
        className="square"
        disabled={!offset}
        aria-label="Previous page"
        onClick={() => move(offset - step)}
      >
        <ArrowLeft size={14} />
      </button>
      <button
        className="square"
        disabled={offset + step >= total}
        aria-label="Next page"
        onClick={() => move(offset + step)}
      >
        <ArrowRight size={14} />
      </button>
    </div>
  );
}
export function badge(p: Point) {
  return (
    <span className={"badge " + (!p.tests ? "zero" : p.tests === 1 ? "one" : "many")}>
      {p.side}
    </span>
  );
}
export function useDelay(value: string) {
  const [s, set] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => set(value), 160);
    return () => clearTimeout(t);
  }, [value]);
  return s;
}
export function Locations({
  ctx,
  test,
  initial,
  functionId,
  state,
  onSelect,
}: {
  ctx: Ctx;
  test?: number;
  initial: string;
  functionId?: string;
  state: string;
  onSelect?: (p: Point) => void;
}) {
  const [q, setQ] = useState("");
  const [kind, setKind] = useState(initial);
  const [offset, setOffset] = useState(0);
  const query = useDelay(q);
  const { value: v, error } = useData<{ total: number; rows: Point[] }>(
    api("locations", {
      ...ctx.base,
      state,
      kind,
      offset,
      q: query,
      ...(test === undefined ? {} : { case: test }),
      ...(functionId ? { function: functionId } : {}),
    }),
    ctx.refresh,
  );
  return (
    <div className="panel locations">
      <div className="filters">
        <Find
          value={q}
          label="Find a function or file:line"
          onChange={(s) => {
            setQ(s);
            setOffset(0);
          }}
        />
        <select
          aria-label="Point type"
          value={kind}
          onChange={(e) => {
            setKind(e.target.value);
            setOffset(0);
          }}
        >
          <option value="all">All sites</option>
          <option value="branch">Branch outcomes</option>
          <option value="entry">Function entries</option>
          <option value="true">True only</option>
          <option value="false">False only</option>
        </select>
        <Pages offset={offset} step={40} total={v?.total ?? 0} move={setOffset} />
      </div>
      {!v ? (
        <Wait error={error} />
      ) : !v.total ? (
        <Wait error="No matching sites." />
      ) : (
        <div className="site-table">
          <div className="site-grid captions">
            <span>Native function</span>
            <span>Source</span>
            <span>Outcome</span>
            <span>Tests</span>
          </div>
          {v.rows.map((p) => (
            <button
              className="site-grid site-row"
              key={p.id}
              title={
                p.symbol +
                " · " +
                p.owner +
                ":" +
                p.start +
                " · Site #" +
                p.id +
                (p.side === "entry" ? "" : " · Branch " + p.ordinal + " · Expansion " + p.expansion)
              }
              onClick={
                onSelect
                  ? () => onSelect(p)
                  : () =>
                      ctx.go("Source", {
                        file: p.source,
                        point: p.id,
                        ...(test === undefined ? {} : { case: test }),
                      })
              }
            >
              <code>{p.symbol}</code>
              <code title={p.source}>
                {basename(p.source)}:{p.line}:{p.col}
              </code>
              {badge(p)}
              <b>{num(p.tests)}</b>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
