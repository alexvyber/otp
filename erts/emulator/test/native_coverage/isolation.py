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
"""Classify ungrouped cases from the pinned emulator inventory and BEAM calls."""

from collections import Counter
import json

# Only this tree has been audited for implicit dependencies and resource risks.
# Another revision needs a fresh review before it can widen the pilot.
REVISION = "d7a1f7dd393ae7aa3ff1c86885d73fc75220fc7a"
CALLBACKS = ("suite/0", "all/0", "groups/0", "init_per_suite/1", "end_per_suite/1",
             "init_per_testcase/2", "end_per_testcase/2")
SUITE_BLOCKS = {
    "native-fixture": """alloc async_ports busy_port ddll dirty_nif driver erl_drv_thread
        mtx nif port port_bif send_term system_profile""",
    "external-runtime": "lttng lcnt os_signal jit dump",
    "peer-node": "distribution smoke_test",
    "benchmark": "estone map",
}
BLOCKED = {name + "_SUITE": reason for reason, names in SUITE_BLOCKS.items()
           for name in names.split()}

# Include the generated variants of cases that exercise address-space limits,
# exhaust VM tables or require unusually large inputs.
STRESS = frozenset("""
    bs_append_overflow system_limit match_huge_bin match_huge_int huge_tail
    huge_skip_size big_asymmetric_tests big_binary_to_and_from_list
    t2b_system_limit t_iolist_size_huge_list t_iolist_size_huge_bad_arg_list
    large big_binary_to_term b2t_used_big huge_bitstring_relop toobig
    shift_limit_1 t_append_element_upper_boundry t_list_to_upper_boundry_tuple
    t_make_upper_boundry_tuple_2 iter_max_files iter_max_procs max_heap_size
    module_limit module_limit_barrier export_limit export_limit_barrier atom_limit cons_bomb
    ets_limit no_pid_wrap pid_wrap port_wrap process_info_blast
""".split())

# These library calls stay within the private VM or operate on its test data.
# Follow calls into compiled test helpers instead of trusting their module name.
LIBRARY = frozenset("""
    application atomics beam_asm beam_lib binary calendar code compile counters ct
    ct_event dict erl_anno erl_bifs erl_error erl_eval erl_internal erl_parse erl_pp
    erl_scan erl_syntax erlang error_logger erts_debug erts_internal ets file filelib filename
    gb_sets gb_trees io io_lib lists logger maps math ordsets orddict persistent_term
    prim_eval proplists queue rand re records seq_trace sets sofs string sys test_server timer
    trace unicode zlib
""".split())
PEER = frozenset("peer rpc erpc net_kernel net_adm slave ct_slave global pg".split())
NATIVE = frozenset("erl_ddll prim_inet inet inet_db gen_tcp gen_udp socket".split())
FORBIDDEN = frozenset("""
    halt load_nif open_port port_command port_control start_node stop_node
    start_peer start_slave start_cover
""".split())


def dependency(module, signature):
    name = signature.split("/")[0]
    if module == "os" and name in ("type", "timestamp", "system_time"):
        return None
    if module in PEER and (module, signature) != ("net_kernel", "disconnect/1"):
        return "peer-node"
    if module in NATIVE or name in FORBIDDEN:
        return "external-runtime"
    if module == "dynamic" or (module == "erlang" and
                               (name == "apply" or name.startswith("spawn") and
                                signature not in ("spawn/1", "spawn_link/1", "spawn_monitor/1",
                                                  "spawn_opt/2"))):
        return "dynamic-call"
    if module not in LIBRARY and module != "net_kernel":
        return "unverified-module"
    return None


def inspect(suite, case, modules):
    """Trace callback and case roots, including local recursion and captured funs."""
    info = modules[suite]
    entry = case + "/1"
    if entry not in info["exports"]:
        return "missing-export", entry
    if ("init_per_suite/1" in info["exports"]) != ("end_per_suite/1" in info["exports"]):
        return "missing-callback", "incomplete suite callback pair"
    roots = [entry, *info["on_load"], *(f for f in CALLBACKS if f in info["exports"])]
    if case + "/0" in info["exports"]:
        roots.append(case + "/0")
    todo = [(suite, f) for f in roots]
    seen = set()
    while todo:
        module, fn = todo.pop()
        if (module, fn) in seen:
            continue
        seen.add((module, fn))
        if module not in modules:
            reason = dependency(module, fn)
            if reason:
                return reason, module + ":" + fn
            continue
        if fn in ("module_info/0", "module_info/1"):
            continue
        clauses = modules[module]["functions"].get(fn)
        if not clauses:
            return "missing-function", module + ":" + fn
        for match, calls in clauses:
            if match is None or match == case:
                for target, signature in calls:
                    # In this pinned source these four wrappers bind the module
                    # to id(erlang) to test dynamically dispatched integer BIFs.
                    if (target == "dynamic" and signature == "remote" and
                            module == "bitops_SUITE" and fn in ("ctz/1", "popcnt/1", "sw/1", "uw/1")):
                        continue
                    todo.append((target, signature))
        todo.extend((module, name) for name in modules[module]["on_load"])
    return "isolated", "checked case and callbacks"


def classify(catalog, modules):
    labels = Counter(tuple(json.loads(key)[::2]) for key, _, _ in catalog)
    result = []
    audit = []
    for key, kind, specs in catalog:
        if kind == "review":
            suite, path, case, occurrence = json.loads(key)
            source = suite.replace("_no_opt_SUITE", "_SUITE").replace("_stripped_types_SUITE", "_SUITE")
            if path or occurrence != 1 or labels[suite, case] != 1:
                kind, why = "ambiguous-selector", case
            elif source in BLOCKED:
                kind, why = BLOCKED[source], source
            elif case in STRESS:
                kind, why = "resource-limit", case
            else:
                kind, why = inspect(suite, case, modules)
            audit.append(dict(id=json.loads(key), disposition=kind, reason=why))
        result.append((key, kind, specs))
    return result, audit
