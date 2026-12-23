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
import { useEffect, useRef, useState } from "react";
import { basename, heat, nameOf, num, type MatrixData } from "./model";
import { api, useData, useDelay, Find, Pages, Wait, type Ctx } from "./ui";

function Grid({ ctx, v, start }: { ctx: Ctx; v: MatrixData; start: number }) {
  const node = useRef<HTMLCanvasElement>(null);
  const rows = v.tests.slice(start, start + 20);
  const width = 90 * v.columns.length;
  const height = 36 * rows.length;
  useEffect(() => {
    const canvas = node.current!;
    const scale = window.devicePixelRatio || 1;
    canvas.width = width * scale;
    canvas.height = height * scale;
    const g = canvas.getContext("2d")!;
    g.scale(scale, scale);
    v.columns.forEach((col, x) =>
      col.hits.slice(start, start + 20).forEach((n, y) => {
        g.fillStyle = n ? "rgba(9,113,102," + heat(n, col.total) + ")" : "#f1f4f6";
        g.fillRect(x * 90 + 1, y * 36 + 1, 88, 34);
      }),
    );
  }, [v, start, width, height]);
  return (
    <div className="matrix-scroll">
      <div className="matrix" style={{ width: width + 192 }}>
        <div className="axes">
          <b>Test / total sites</b>
          {v.columns.map((c) => (
            <div key={c.label} title={c.label}>
              <code>{basename(c.label).split(" ").at(-1)}</code>
              {num(c.total)}
            </div>
          ))}
        </div>
        <div className="matrix-body">
          <canvas aria-hidden="true" ref={node} style={{ width, height }} />
          {rows.map((id, y) => {
            const c = ctx.data.cases[id];
            return (
              <div key={id} className="matrix-row">
                <button
                  title={nameOf(c)}
                  className="matrix-case"
                  onClick={() => ctx.go("Tests", { case: id })}
                >
                  <code>{c.key[2]}</code>
                </button>
                {v.columns.map((col) => {
                  const i = start + y,
                    n = col.hits[i],
                    point = col.links[i];
                  const title = nameOf(c) + " · " + col.label + " · " + num(n) + " of " + num(col.total);
                  return (
                    <button
                      key={col.label}
                      disabled={point === null}
                      title={title}
                      aria-label={title}
                      className={heat(n, col.total) > 0.78 ? "dark" : ""}
                      onClick={() => ctx.go("Source", { case: id, point: point! })}
                    >
                      {num(n)}
                    </button>
                  );
                })}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

export function Matrix(ctx: Ctx) {
  const [offset, setOffset] = useState(0);
  const [start, setStart] = useState(0);
  const [level, setLevel] = useState("file");
  const [metric, setMetric] = useState("branch");
  const [q, setQ] = useState("");
  const query = useDelay(q);
  const { value: v, error } = useData<MatrixData>(
    api("matrix", { ...ctx.base, offset, level, metric, q: query }),
    ctx.refresh,
  );
  return (
    <section className="panel">
      <div className="filters">
        <Find
          label="Filter columns"
          value={q}
          onChange={(s) => {
            setQ(s);
            setOffset(0);
          }}
        />
        <select
          aria-label="Group by"
          value={level}
          onChange={(e) => {
            setLevel(e.target.value);
            setOffset(0);
          }}
        >
          <option value="area">Directory</option>
          <option value="file">File</option>
          <option value="function">Function</option>
        </select>
        <select
          aria-label="Metric"
          value={metric}
          onChange={(e) => {
            setMetric(e.target.value);
            setOffset(0);
          }}
        >
          <option value="branch">Branch outcomes</option>
          <option value="entry">Function entries</option>
        </select>
        <Pages offset={offset} step={10} total={v?.total ?? 0} move={setOffset} />
      </div>
      {!v ? (
        <Wait error={error} />
      ) : !v.total ? (
        <Wait error="No matching columns." />
      ) : (
        <>
          <Grid ctx={ctx} v={v} start={start} />
          <div className="matrix-footer">
            <span>Distinct sites reached by each test · select a count to inspect its first site</span>
            <span>
              0% <i /> 100%
            </span>
            {v.tests.length > 20 && (
              <Pages offset={start} step={20} total={v.tests.length} move={setStart} />
            )}
          </div>
        </>
      )}
    </section>
  );
}
