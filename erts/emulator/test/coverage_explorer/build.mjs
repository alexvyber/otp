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
import { build } from "esbuild";
import { copyFile } from "node:fs/promises";

const shared = {
  bundle: true,
  minify: true,
  outdir: "dist",
  target: "es2022",
  legalComments: "eof",
  loader: { ".woff2": "file", ".ttf": "file" },
};
await build({ ...shared, entryPoints: ["app.tsx"], splitting: true, format: "esm" });
await build({ ...shared, entryPoints: { worker: "monaco-editor/esm/vs/editor/editor.worker.js" } });
await copyFile("index.html", "dist/index.html");
