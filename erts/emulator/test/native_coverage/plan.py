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
"""Join the inventory to a measured build without inferring case independence."""

import json
import re
import subprocess

from .build import HERE, TEST, digest, environment
from .profiles import VM_ARGS, llvm

REVIEWED = frozenset("""
    packed_registers apply_last apply_last_bif heap_sizes big_lists fconv
    select_val select_tuple_arity swap_temp_apply beam_init_yregs
    beam_register_cache put_list_dealloc
""".split())


def disposition(row, selections):
    suite, path, case, occurrence = row["id"]
    groups = row["groups"]
    if all(skips for _, skips in selections):
        return "skipped"
    if suite in ("a_SUITE", "z_SUITE"):
        return "cross-suite"
    if any("repeat" in p for g in groups for p in g["properties"] if isinstance(p, dict)):
        return "repeat"
    for mode in ("parallel", "sequence"):
        if any(g["mode"] == mode for g in groups):
            return mode
    if path or groups:
        return "group"
    if suite == "beam_SUITE" and case in REVIEWED and occurrence == 1:
        return "isolated"
    return "review"


def catalog(report):
    if report["schema"] != 1 or report["spec"] != "all" or report["unresolved"]:
        raise ValueError("Incomplete inventory")
    items = {}
    for plan in report["reports"]:
        for suite in plan["suites"]:
            for row in suite["cases"]:
                key = json.dumps(row["id"])
                original, selections = items.setdefault(key, (row, []))
                if (row["groups"] != original["groups"] or
                        row["id"] != [suite["suite"], [g["name"] for g in row["groups"]],
                                      row["testcase"], row["occurrence"]]):
                    raise ValueError("Conflicting case identity")
                selections.append((plan["spec"], row["skip_reasons"]))
    index = {json.dumps(item["id"]): item["specs"] for item in report["case_index"]}
    actual = {k: sorted(set(s for s, _ in v)) for k, (_, v) in items.items()}
    if (not items or len(index) != len(report["case_index"]) or
            len(items) != report["case_count"] or index != actual or
            any(len(actual[k]) != len(v) for k, (_, v) in items.items())):
        raise ValueError("Inventory index mismatch")
    return [(key, disposition(row, specs), json.dumps(specs))
            for key, (row, specs) in sorted(items.items())]


def verify_build(work, manifest):
    tree = work / "otp"
    if (digest(tree / manifest["binary"]) != manifest["sha256"] or
            digest(tree / "bin/start.boot") != manifest["boot"]):
        raise ValueError("VM or boot script changed")
    subprocess.run(["git", "-C", tree, "diff", "--quiet", manifest["commit"], "--"],
                   check=True)


def prepare(work, ebin):
    tree = work / "otp"
    manifest = json.loads((work / "build.json").read_text())
    verify_build(work, manifest)
    for tool in ("llvm-cov", "llvm-profdata"):
        if llvm(tool, "--version").decode().strip() != manifest["tools"][tool]:
            raise ValueError(f"{tool} changed since the VM build")
    target = tree / "erts/emulator/test"
    env = dict(environment(work), ERL_TOP=str(tree), ERL_FLAGS="+S 2:2 +A 1 -start_epmd false")
    modules = subprocess.check_output(
        ["make", "-s", "-f", "Makefile", "-f", TEST / "inventory/modules.mk", "-f", "-",
         "coverage-manifest"], cwd=target, env=env, text=True,
        input="coverage-manifest: ; @echo $(INVENTORY_SUITES)\n").split()
    subprocess.run([tree / "bin/erlc", "-o", ebin, "+deterministic",
                    tree / "lib/common_test/test_server/ts_install_cth.erl",
                    TEST / "inventory/emulator_inventory.erl", target / "beam_SUITE.erl",
                    HERE / "native_coverage_cth.erl", HERE / "native_idle_SUITE.erl"],
                   env=env, cwd=ebin, check=True)
    data = target / "beam_SUITE_data"
    (ebin / data.name).symlink_to(data)
    report = subprocess.check_output(
        [tree / "bin/erl", "-noshell", "-pa", ebin, "-eval",
         "ok=emulator_inventory:main(init:get_plain_arguments()), halt().",
         "-extra", "all", *modules], cwd=target, env=env)
    (ebin / "inventory.json").write_bytes(report)
    notes = llvm("llvm-readelf", "-n", tree / manifest["binary"]).decode()
    build_id, = re.findall(r"Build ID: (\w+)", notes)
    version = (tree / "erts/vsn.mk").read_text()
    erts, = re.findall(r"^VSN\s*=\s*(\S+)", version, re.M)
    otp = (tree / "OTP_VERSION").read_text().split(".")[0]
    manifest.update(elf_id=build_id, runtime=dict(otp=otp, erts=erts, flavor="jit"),
                    engine={f.name: digest(f) for f in HERE.glob("*.py") if f.name != "tests.py"},
                    vm_args=VM_ARGS, inventory=digest(ebin / "inventory.json"),
                    inputs={f.name: digest(f) for f in [*ebin.glob("*.beam"), *data.glob("*.S")]})
    return manifest, catalog(json.loads(report))
