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
"""Validate one Common Test execution and decode its LLVM source counters."""

import json
from functools import cache
import os
import re
import signal
import subprocess

from .build import digest, environment

VM_ARGS = ["+S", "2:2", "+A", "1", "-start_epmd", "false", "-noshell", "-noinput"]
TIMETRAPS = {"binary_SUITE:bad_terms": 2}
SCOPE = tuple("erts/emulator/" + name + "/" for name in ("beam", "drivers", "nifs", "sys"))


class Skipped(Exception):
    """Common Test explicitly skipped the requested execution."""


def launch(args, folder, env, timeout):
    with (folder / "vm.log").open("xb") as log, subprocess.Popen(
            args, cwd=folder, env=env, stdout=log, stderr=subprocess.STDOUT,
            start_new_session=True) as proc:
        try:
            code = proc.wait(timeout)
        except BaseException:
            os.killpg(proc.pid, signal.SIGKILL)
            raise
        if code:
            raise ValueError(f"VM exit {code}")
        return proc.pid


def verify_log(text, suite, case, framework=False):
    records = re.split(r"^=case\s+", text, flags=re.M)[1:]
    names = [r.splitlines()[0].strip() for r in records]
    owner = "ct_framework" if framework else suite
    expected = [owner + ":init_per_suite", suite + ":" + case, owner + ":end_per_suite"]
    if names != expected or any(re.findall(r"^=result\s+(\w+)", r, re.M) != ["ok"]
                                for r in records):
        raise ValueError("Unexpected CT records or callback failure")
    if len(re.findall(r"^=finished\s+", text, re.M)) != 1:
        raise ValueError("Missing or repeated CT footer")
    for field, count in (("cases", 1), ("successful", 1), ("failed", 0),
                         ("user_skipped", 0), ("auto_skipped", 0)):
        if re.findall(r"^=" + field + r"\s+(\d+)\s*$", text, re.M) != [str(count)]:
            raise ValueError("Bad CT count for " + field)


def verify(folder, suite, case, pid, runtime, framework=False, label=None):
    result = json.loads((folder / "result.json").read_text())
    counts = result.pop("counts")
    if result != dict(runtime, pid=pid):
        raise ValueError("Wrong VM or PID")
    if counts in ([0, 0, 1, 0], [0, 0, 0, 1]):
        raise Skipped(str(counts))
    if counts != [1, 0, 0, 0]:
        raise ValueError(f"Unexpected CT result {counts}")
    events = (folder / "events.jsonl").read_text().splitlines()
    if [json.loads(e) for e in events] != [
            dict(phase=p, suite=suite, testcase=case, groups=[]) for p in ("start", "finish")]:
        raise ValueError("Unexpected CT events")
    log, = folder.glob("ct_run.*/*.logs/run.*/suite.log")
    verify_log(log.read_text(), suite, label or case, framework)
    raw, = folder.glob("*.profraw")
    if raw.name != f"{pid}.profraw" or not raw.stat().st_size:
        raise ValueError("Empty or foreign profile")
    return raw


def decode(report, root):
    @cache
    def relative(name):
        return os.path.relpath(name, root)

    if (report["type"] != "llvm.coverage.json.export" or
            not report["version"].startswith("2.")):
        raise ValueError("Unknown llvm-cov export")
    unit, = report["data"]
    points = {}
    for fn in unit["functions"]:
        names = [relative(f) for f in fn["filenames"]]
        region = fn["regions"][0]
        source = names[region[5]]
        if not source.startswith(SCOPE) or not source.endswith((".c", ".cpp")):
            continue
        owner = (source, fn["name"], *region[:4])
        entry = (*owner, -1, "entry", source, *region[:4], region[5], region[6])
        if entry in points:
            raise ValueError(f"Ambiguous function {owner}")
        points[entry] = fn["count"]
        for ordinal, branch in enumerate(fn["branches"]):
            line, col, end, last, yes, no, file_id, expansion, kind = branch
            if kind != 4:
                raise ValueError("Unknown branch kind")
            for side, n in (("true", yes), ("false", no)):
                key = (*owner, ordinal, side, names[file_id], line, col,
                       end, last, file_id, expansion)
                points[key] = n
    if not any(points.values()) or any(type(n) is not int or n < 0 for n in points.values()):
        raise ValueError("Empty or invalid counters")
    return points


def llvm(*command):
    result = subprocess.run(command, capture_output=True, check=True, timeout=180)
    if result.stderr:
        raise ValueError(result.stderr.decode(errors="replace")[:500])
    return result.stdout


def export(raw, binary, root, build_id):
    prof = raw.with_suffix(".profdata")
    llvm("llvm-profdata", "merge", "-sparse", raw, "-o", prof)
    ids = llvm("llvm-profdata", "show", "--binary-ids", prof).decode()
    if ids.partition("Binary IDs:")[2].split() != [build_id]:
        raise ValueError("Wrong profile build ID")
    report = llvm("llvm-cov", "export", binary, "-skip-expansions", "-instr-profile=" + str(prof))
    return decode(json.loads(report), root)


def measure(work, manifest, ebin, folder, suite, case, timeout):
    tree = work / "otp"
    binary = tree / manifest["binary"]
    env = dict(environment(folder), ROOTDIR=str(tree), BINDIR=str(binary.parent),
               PROGNAME="erl", EMU="beam", LLVM_PROFILE_FILE=str(folder / "%p.profraw"))
    selector = f"{suite}:{case}"
    multiplier = manifest.get("timetraps", {}).get(selector, 1)
    pid = launch([binary.parent / "erlexec", *VM_ARGS, "-pa", ebin, "-eval",
                  "ok=apply(native_coverage_cth,run,init:get_plain_arguments()),halt().",
                  "-extra", ebin, folder, suite, case, str(multiplier)], folder, env, timeout)
    raw = verify(folder, suite, case, pid, manifest["runtime"],
                 suite in manifest.get("framework", []), manifest.get("labels", {}).get(selector))
    return pid, digest(raw), export(raw, binary, tree, manifest["elf_id"])
