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
import { useEffect, useRef } from "react";
import * as monaco from "monaco-editor/esm/vs/editor/editor.api.js";
import "monaco-editor/esm/vs/basic-languages/cpp/cpp.contribution.js";
import { groupLines, lineState, type Point } from "./model";

Object.assign(self, { MonacoEnvironment: { getWorker: () => new Worker("/worker.js") } });

export default function Editor({
  text,
  points,
  active,
  onLine,
}: {
  text: string;
  points: Point[];
  active: Point;
  onLine: (n: number) => void;
}) {
  const node = useRef<HTMLDivElement>(null);
  const instance = useRef<monaco.editor.IStandaloneCodeEditor | null>(null);
  const callback = useRef(onLine);
  callback.current = onLine;
  useEffect(() => {
    const model = monaco.editor.createModel(text, "cpp");
    const ed = monaco.editor.create(node.current!, {
      model,
      readOnly: true,
      occurrencesHighlight: "off",
      selectionHighlight: false,
      domReadOnly: true,
      automaticLayout: true,
      fontSize: 13,
      lineHeight: 22,
      glyphMargin: true,
      folding: false,
      minimap: { enabled: false },
      scrollBeyondLastLine: false,
      renderLineHighlight: "line",
      fontFamily: "ui-monospace, SFMono-Regular, Consolas, monospace",
      ariaLabel: "Native source code",
      stickyScroll: { enabled: false },
      links: false,
      overviewRulerLanes: 0,
      contextmenu: false,
      matchBrackets: "never",
    });
    instance.current = ed;
    const listen = ed.onMouseDown((e) => {
      if (e.target.position) callback.current(e.target.position.lineNumber);
    });
    const enter = ed.onKeyDown((e) => {
      if (e.keyCode === monaco.KeyCode.Enter) callback.current(ed.getPosition()!.lineNumber);
    });
    return () => {
      enter.dispose();
      listen.dispose();
      ed.dispose();
      model.dispose();
      instance.current = null;
    };
  }, [text]);
  useEffect(() => {
    const marks = instance.current!.createDecorationsCollection(
      Array.from(groupLines(points), ([line, row]) => ({
        range: new monaco.Range(line, 1, line, 1),
        options: {
          isWholeLine: true,
          className: "cov-" + lineState(row),
          linesDecorationsClassName: "rail-" + lineState(row),
          glyphMarginClassName: active.line === line ? "current-site" : undefined,
          hoverMessage: {
            value: row.filter((p) => p.tests).length + " of " + row.length + " native points observed",
          },
        },
      })),
    );
    return () => marks.clear();
  }, [points, active, text]);
  useEffect(() => {
    const ed = instance.current!;
    ed.setPosition({ lineNumber: active.line, column: active.col });
    ed.revealLineInCenter(active.line);
  }, [active.line, active.col, text]);
  return <div ref={node} className="editor" />;
}
