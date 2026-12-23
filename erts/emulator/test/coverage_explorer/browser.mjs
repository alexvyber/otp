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
import { after, before, test } from "node:test";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { createInterface } from "node:readline";
import assert from "node:assert/strict";
import { chromium } from "playwright-core";

// Use ephemeral native indexes and the real HTTP server even without a VM build.
const fixture = String.raw`
from pathlib import Path
import tempfile
from serve import server
from test_explorer import fixture

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    fixture(root/"first")
    fixture(root/"second")
    import sqlite3
    for name, ids in [("left","4,5"), ("right","1,2,3")]:
        with sqlite3.connect(fixture(root/name)) as db:
            db.execute(f"DELETE FROM hits WHERE run IN ({ids})")
            db.execute(f"DELETE FROM runs WHERE id IN ({ids})")
        db.close()
    with server(root, 0, Path("dist").resolve(), ["combined=left,right"]) as s:
        print(s.server_port, flush=True)
        s.timeout = 0.1
        import threading, sys
        t = threading.Thread(target=s.serve_forever)
        t.start()
        sys.stdin.read()
        s.shutdown()
        t.join()
`;

let browser, child, url;
const live = process.env.BEAM_URL;
before(async () => {
  child = spawn("python3", ["-B", "-c", fixture], { stdio: ["pipe", "pipe", "inherit"] });
  const lines = createInterface({ input: child.stdout });
  const port = await new Promise((resolve, reject) => {
    lines.once("line", resolve);
    child.once("exit", () => reject(Error("Fixture failed to start")));
    child.once("error", reject);
  });
  url = "http://127.0.0.1:" + port;
  browser = await chromium.launch({ executablePath: process.env.CHROMIUM || "/usr/bin/chromium" });
});
after(async () => {
  await browser?.close();
  if (child?.exitCode === null) {
    const done = once(child, "exit");
    child.stdin.end();
    await done;
  }
});

async function visit(t, base, hash = "") {
  const p = await browser.newPage({ viewport: { width: 1440, height: 940 } });
  const errors = [];
  p.setDefaultTimeout(12000);
  p.on("pageerror", (e) => errors.push(e.stack));
  p.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  p.on("request", (r) => {
    if (r.url().startsWith("http") && new URL(r.url()).origin !== new URL(base).origin)
      errors.push("external request " + r.url());
  });
  t.after(async () => {
    await p.close();
    assert.deepEqual(errors, []);
  });
  await p.goto(new URL(hash, base).href);
  return p;
}
const nav = (p, name) => p.getByRole("link", { name, exact: true }).click();
const click = (p, name) => p.getByRole("button", { name, exact: true }).click();
const text = (p, name) => p.getByText(name, { exact: true }).first().waitFor();
const fit = async (p) =>
  assert.equal(await p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true);
const active = (p, side) =>
  p.locator(".outcomes button[aria-pressed=true]").filter({ hasText: side }).waitFor();
const counts = async (p, row) => p.locator(row).locator("span").allTextContents();

test("Campaign discovery, comparison, refresh and evidence controls", async (t) => {
  const p = await visit(t, url);
  await text(p, "75.0%");
  await p.getByLabel("Compare with").selectOption("second");
  await text(p, "5 matching sites");
  await text(p, "+0 reached");
  await p.getByLabel("Campaign", { exact: true }).selectOption("second");
  await p.waitForURL(/build=second/);
  const updated = p.waitForResponse((r) => r.url().endsWith("/api/campaigns"));
  await click(p, "Refresh campaigns");
  await updated;
  await click(p, "Both runs");
  await text(p, "25.0%");
  await click(p, "Excluding idle");
  await text(p, "0.0%");
  await nav(p, "Matrix");
  await p.locator("canvas").waitFor();
  assert.equal(await p.locator(".matrix-row").count(), 1);
  await p.getByLabel("Metric").selectOption("entry");
  await p.locator(".matrix-row button:disabled").waitFor();
});

test("Combined unique hits and campaign-specific idle counts", async (t) => {
  const p = await visit(t, url);
  await text(p, "Combined coverage");
  await text(p, "4 idle controls");
  await text(p, "3 sites unique to one test");
  await p.locator(".ranking").first().click();
  await text(p, "2 unique branch outcomes");
  await text(p, "Campaign · left");
  await text(p, "1–2 of 2");
  await click(p, "All hits");
  await text(p, "1–3 of 3");
  await click(p, "Unique hits");
  await p.locator(".site-row").first().click();
  await text(p, "Idle left");
  await text(p, "Idle right");
  await p.locator(".pair").waitFor();
  await nav(p, "Gaps");
  await p.getByLabel("Rank gaps by").selectOption("entry");
  await text(p, "No matching gaps.");
  await p.getByLabel("Rank gaps by").selectOption("branch");
  await p.getByLabel("Filter functions or files").fill("absent");
  await text(p, "No matching gaps.");
  await click(p, "Clear");
  await p.locator(".gap-item").click();
  await p.locator(".site-row").click();
  await active(p, "true");
});

test("Inventory preserves failures, incomplete and unmeasured tests", async (t) => {
  const p = await visit(t, url, "#tests");
  await text(p, "demo_SUITE:a");
  await text(p, "Run 1 · failed · 0.00s");
  await p.getByLabel("Find a test or suite").fill("review");
  await p.locator(".test-list button").click();
  await text(p, "demo_SUITE:c");
  await text(p, "review · No accepted measurements");
  assert.equal(await p.locator(".locations").count(), 0);
  await click(p, "Clear");
  await p.locator(".test-list button").filter({ hasText: "1/2 accepted" }).click();
  await click(p, "Both runs");
  await text(p, "isolated · Missing second successful attempt");
});

test("Header expansions, missing vs zero, keyboard navigation and deep links", async (t) => {
  const p = await visit(t, url, "#source?point=2");
  await p.locator(".monaco-editor").waitFor();
  await active(p, "false");
  assert.deepEqual(await counts(p, ".hit-grid.included"), ["2", "7"]);
  await text(p, "Defined in erts/emulator/beam/unit.c:2");
  assert.equal(await p.getByLabel("Source file").inputValue(), "erts/include/unit.h");
  await p.getByLabel("Site on this line").selectOption("4");
  await p.locator(".included[title='demo_SUITE:b']").waitFor();
  assert.deepEqual(await counts(p, ".hit-grid.included"), ["6", "—"]);
  await click(p, "Next gap");
  await active(p, "true");
  await p.reload();
  await active(p, "true");
  assert.equal(await p.getByLabel("Site on this line").inputValue(), "5");
  await p.getByLabel("Source file").selectOption("erts/emulator/beam/unit.c");
  await active(p, "entry");
  await click(p, "Previous gap");
  await text(p, "No uncovered sites in this file");
  await p.getByLabel("Line number").fill("1");
  await p.getByLabel("Line number").press("Enter");
  await text(p, "No indexed site on line 1");
  await p.locator(".monaco-editor .view-line").last().click();
  await p.keyboard.press("Enter");
  await active(p, "entry");
});

test("Gaps, single-test filters and no results", async (t) => {
  const p = await visit(t, url, "#gaps");
  await p.locator(".gap-item").waitFor();
  await text(p, "1–1 of 1");
  await p.locator(".gap-item").click();
  await p.locator(".site-row").waitFor();
  await click(p, "One test · 3");
  await text(p, "1–3 of 3");
  await p.getByLabel("Point type").selectOption("true");
  await text(p, "1–1 of 1");
  await p.getByLabel("Find a function or file:line").fill("missing");
  await text(p, "No matching sites.");
  await click(p, "Clear");
  await p.locator(".site-row").click();
  await active(p, "true");
  await p.locator(".hit-grid.included").click();
  await text(p, "demo_SUITE:a");
});

test("Global site search finds covered entries and opens the measured source", async (t) => {
  const p = await visit(t, url, "#source");
  await click(p, "Find sites");
  await p.getByLabel("Point type").selectOption("entry");
  await p.getByLabel("Find a function or file:line").fill("demo");
  await text(p, "1–1 of 1");
  await p.locator(".site-row").click();
  await active(p, "entry");
  assert.equal(await p.locator(".hit-grid.included").count(), 2);
  assert.equal(await p.getByLabel("Source file").inputValue(), "erts/emulator/beam/unit.c");
  await p.locator(".hit-grid.included").first().click();
  await text(p, "demo_SUITE:a");
});

test("Canvas drill-down and responsive layout", async (t) => {
  const p = await visit(t, url, "#matrix");
  await p.locator("canvas").waitFor();
  await p.waitForFunction(
    () => document.querySelector("canvas")?.getContext("2d").getImageData(5, 5, 1, 1).data[3] > 0,
  );
  await p.getByLabel("Group by").selectOption("area");
  await text(p, "beam");
  await p.getByLabel("Group by").selectOption("function");
  await text(p, "demo");
  await p.getByLabel("Filter columns").fill("none");
  await text(p, "No matching columns.");
  await click(p, "Clear");
  await p
    .locator(".matrix-row")
    .first()
    .getByRole("button", { name: / · .*demo · 2 of 4/ })
    .click();
  await p.locator(".included[aria-current=true]").waitFor();
  await active(p, "false");
  const pair = p.getByRole("table", { name: "Raw counts by outcome" });
  assert.deepEqual(await pair.locator("th").allTextContents(), ["Observation", "true", "false"]);
  assert.deepEqual(await pair.locator("td").allTextContents(), [
    "Run 1",
    "5",
    "2",
    "Run 2",
    "0",
    "7",
    "Idle 1",
    "0",
    "0",
    "Idle 2",
    "1",
    "0",
  ]);
  await p.setViewportSize({ width: 390, height: 844 });
  await p.locator(".monaco-editor").waitFor();
  await fit(p);
  for (const [name, selector] of [
    ["Overview", ".meter"],
    ["Tests", ".site-row"],
    ["Gaps", ".gap-item"],
    ["Matrix", "canvas"],
  ]) {
    await nav(p, name);
    await p.locator(selector).first().waitFor();
    await fit(p);
  }
});

test(
  "Complete beam_SUITE campaign: raw counts and test → source → test",
  { skip: !live },
  async (t) => {
    const p = await visit(t, live, new URL(live).hash);
    await p.getByLabel("Rank tests by").selectOption("outcomes");
    await text(p, "12 tests with both attempts");
    await text(p, "2 idle controls");
    await p.locator(".ranking").filter({ hasText: "heap_sizes" }).click();
    await text(p, "beam_SUITE:heap_sizes");
    await click(p.locator(".locations"), "Next page");
    await p.locator(".locations .pages").getByText(/^41–/).waitFor();
    await click(p.locator(".locations"), "Previous page");
    await p.getByLabel("Find a function or file:line").fill("erl_gc.c:364");
    await text(p, "1–1 of 1");
    await p.locator(".site-row").click();
    await active(p, "false");
    await text(p, "Line 364");
    await p.locator(".monaco-editor .cov-partial").first().waitFor();
    const expected = await p.request.get(
      new URL("/api/detail?" + new URL(p.url()).hash.split("?")[1], live).href,
    );
    const point = (await expected.json()).find((x) => x.side === "false");
    const caseId = Number(new URLSearchParams(new URL(p.url()).hash.split("?")[1]).get("case"));
    const hits = point.hits.find((h) => h.case === caseId);
    assert.ok(hits.included);
    assert.deepEqual(
      await p.locator(".pair tbody tr:nth-child(-n+2) td:last-child").allTextContents(),
      hits.runs.map((n) => n.toLocaleString("en-US")),
    );
    assert.deepEqual(
      await counts(p, ".hit-grid[aria-current=true]"),
      hits.runs.map((n) => n.toLocaleString("en-US")),
    );
    await p.locator(".outcomes button").filter({ hasText: "true" }).click();
    await active(p, "true");
    await p.locator(".hit-grid[aria-current=true]").click();
    await text(p, "beam_SUITE:heap_sizes");
    await nav(p, "Matrix");
    await p.locator(".matrix-row").first().waitFor();
    await click(p.locator(".filters"), "Next page");
    await p.locator(".filters .pages").getByText(/^11–/).waitFor();
    await p.getByLabel("Filter columns").fill("big.c");
    await text(p, "1–1 of 1");
    assert.equal(await p.locator(".matrix-row").count(), 12);
    await p
      .locator(".matrix-row")
      .filter({ hasText: "put_list_dealloc" })
      .locator("button")
      .last()
      .click();
    await p.locator(".included[aria-current=true]").waitFor();
    await p.getByLabel("Line number").fill("1884");
    await click(p, "Go to line");
    await text(p, "Line 1884");
    await p.locator(".outcomes button").filter({ hasText: "false" }).click();
    await active(p, "false");
    await click(p, "Both runs");
    await active(p, "false");
    await click(p, "Excluding idle");
    await active(p, "false");
    await p.locator(".hit-grid[aria-current=true]").click();
    await text(p, "beam_SUITE:put_list_dealloc");
  },
);

const combined = process.env.COMBINED_URL;
test(
  "Combined campaign: complete pairs, unique hits and ranked native gaps",
  { skip: !combined },
  async (t) => {
    const p = await visit(t, combined, "#overview?build=combined");
    p.setDefaultTimeout(90000);
    await text(p, "737 tests with both attempts");
    await text(p, "6 idle controls");
    await text(p, "Combined coverage");
    await p.locator(".ranking").first().click();
    await p.locator(".site-row").first().waitFor();
    assert.ok(
      (await p
        .getByRole("button", { name: "Unique hits", exact: true })
        .getAttribute("aria-pressed")) === "true",
    );
    assert.ok((await p.locator(".site-row b").allTextContents()).every((x) => x === "1"));
    await p.locator(".site-row").first().click();
    await p.locator(".monaco-editor").waitFor();
    await p.locator(".pair").waitFor();
    assert.equal(await p.locator(".hit-grid.included").count(), 1);
    await nav(p, "Tests");
    for (const name of [
      "binary_SUITE:bad_terms",
      "prim_eval_SUITE:ERL-365",
      "module_info_SUITE:info",
    ]) {
      await p.getByLabel("Find a test or suite").fill(name);
      await p.locator(".test-list button").click();
      await text(p, name);
      await text(p, "Campaign · otp30-recheck");
      assert.equal(await p.locator(".attempts span").filter({ hasText: "ok" }).count(), 2);
    }
    await nav(p, "Gaps");
    await p.locator(".gap-item").first().waitFor();
    const gaps = (await p.locator(".gap-item b").allTextContents()).map((s) =>
      Number(s.split(" / ")[0].replaceAll(",", "")),
    );
    assert.equal(gaps.length, 40);
    assert.deepEqual(
      gaps,
      [...gaps].sort((a, b) => b - a),
    );
    await click(p, "Next page");
    await p.locator(".pages").getByText(/^41–/).waitFor();
    await p.locator(".gap-item").first().click();
    await p.locator(".site-row").first().click();
    await p.locator(".monaco-editor").waitFor();
    await p.locator(".outcomes button[aria-pressed=true]").waitFor();
    assert.equal(await p.locator(".hit-grid.included").count(), 0);
    await nav(p, "Overview");
    for (const mode of ["Both runs", "Excluding idle"]) {
      await click(p, mode);
      await text(p, "737 tests with both attempts");
      await fit(p);
    }
    await p.setViewportSize({ width: 390, height: 844 });
    await fit(p);
  },
);
