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
"""Join the inventory and the measured build to a case isolation plan."""

from concurrent.futures import ThreadPoolExecutor
import json
import re
import subprocess

from . import isolation
from .build import HERE, TEST, digest, environment
from .profiles import TIMETRAPS, VM_ARGS, llvm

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


OPTIONS = {
    "original": [],
    "no_opt": ["+no_copt", "+no_postopt", "+no_ssa_opt", "+no_bsm_opt"],
    "stripped_types": ["+strip_types"],
}


def sources(report, target, ebin, selected):
    """Reproduce the two emulator Makefile variants without editing the tree."""
    suites = {}
    for spec in report["reports"]:
        for s in spec["suites"]:
            name, source, kind = s["suite"], s["source"], s["variant"]
            if name not in selected:
                continue
            expected = source[:-10] + ("" if kind == "original" else "_" + kind) + "_SUITE"
            if (not re.fullmatch(r"[a-zA-Z0-9_]+_SUITE\.erl", source) or
                    name != expected or suites.setdefault(name, (source, kind)) != (source, kind)):
                raise ValueError("Invalid suite source")
    if set(suites) != selected:
        raise ValueError("Missing selected suite")
    generated = ebin / "variants"
    generated.mkdir()
    files = {k: [] for k in OPTIONS}
    for name, (source, kind) in sorted(suites.items()):
        src = target / source
        if kind != "original":
            text = src.read_bytes()
            old = f"-module({src.stem}).".encode()
            if text.count(old) != 1:
                raise ValueError("Missing variant module declaration")
            src = generated / (name + ".erl")
            src.write_bytes(text.replace(old, f"-module({name}).".encode()))
        files[kind].append(src)
        data = target / (source[:-4] + "_data")
        if data.is_dir():
            (ebin / (name + "_data")).symlink_to(data)
    return files


def compile_inputs(tree, env, ebin, files):
    target = tree / "erts/emulator/test"
    helpers = ["erts_test_utils", "crypto_reference", "random_iolist", "ext_records",
               "trace_sessions", "dummy", "literal_area_collector_test"]
    files["original"].extend(target / (m + ".erl") for m in helpers)
    files["original"].extend([tree / "lib/common_test/test_server/ts_install_cth.erl",
                              HERE / "native_coverage_cth.erl", HERE / "native_idle_SUITE.erl",
                              HERE / "native_scan.erl"])

    # This suite inspects the options tuple that deterministic erlc omits.
    metadata = target / "module_info_SUITE.erl"
    original = files["original"]
    special = []
    if metadata in original:
        original.remove(metadata)
        special.append(([], [metadata]))

    def compile_batch(batch):
        opts, paths = batch
        # Without +deterministic the debug data records the compiler cwd.
        # Keep it stable across fresh input directories so resume can verify it.
        cwd = target if metadata in paths else ebin
        subprocess.run([tree / "bin/erlc", "-W0", "+debug_info",
                        "-I", target, "-o", ebin, *opts, *paths],
                       env=env, cwd=cwd, check=True)

    batches = special + [(["+deterministic", *OPTIONS[kind]], paths[i:i+6])
                         for kind, paths in files.items() for i in range(0, len(paths), 6)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(compile_batch, batches))
    subprocess.run([tree / "bin/erl", "-noshell", "-pa", ebin, "-eval",
                    "ok=native_scan:main(init:get_plain_arguments()), halt().",
                    "-extra", ebin], cwd=ebin, env=env, check=True)
    return json.loads((ebin / "calls.json").read_text())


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
    subprocess.run([tree / "bin/erlc", "-o", ebin, "+deterministic", "+debug_info",
                    TEST / "inventory/emulator_inventory.erl"],
                   env=env, cwd=ebin, check=True)
    report = subprocess.check_output(
        [tree / "bin/erl", "-noshell", "-pa", ebin, "-eval",
         "ok=emulator_inventory:main(init:get_plain_arguments()), halt().",
         "-extra", "all", *modules], cwd=target, env=env)
    (ebin / "inventory.json").write_bytes(report)
    inventory = json.loads(report)
    rows = catalog(inventory)
    expanded = manifest["commit"] == isolation.REVISION
    selected = {json.loads(k)[0] for k, kind, _ in rows
                if kind == "isolated" or expanded and kind == "review"}
    files = sources(inventory, target, ebin, selected)
    graph = compile_inputs(tree, env, ebin, files)
    rows, audit = isolation.classify(rows, graph) if expanded else (rows, [])
    (ebin / "classification.json").write_text(json.dumps(audit, indent=2) + "\n")
    framework = sorted(m for m in selected if not {"init_per_suite/1", "end_per_suite/1"}
                       .intersection(graph[m]["exports"]))
    data = target / "beam_SUITE_data"
    notes = llvm("llvm-readelf", "-n", tree / manifest["binary"]).decode()
    build_id, = re.findall(r"Build ID: (\w+)", notes)
    version = (tree / "erts/vsn.mk").read_text()
    erts, = re.findall(r"^VSN\s*=\s*(\S+)", version, re.M)
    otp = (tree / "OTP_VERSION").read_text().split(".")[0]
    labels = {f"{m}:{case}": label for m in selected
              for case, label in graph[m]["labels"].items() if case != label}
    manifest.update(elf_id=build_id, framework=framework, labels=labels,
                    timetraps=TIMETRAPS, compile_metadata=sorted(selected & {"module_info_SUITE"}),
                    classification=digest(ebin / "classification.json"),
                    runtime=dict(otp=otp, erts=erts, flavor="jit"),
                    engine={f.name: digest(f) for f in HERE.glob("*.py") if f.name != "tests.py"},
                    vm_args=VM_ARGS, inventory=digest(ebin / "inventory.json"),
                    inputs={f.name: digest(f) for f in [*ebin.glob("*.beam"), *data.glob("*.S")]})
    return manifest, rows
