<!--
%%
%% %CopyrightBegin%
%%
%% SPDX-License-Identifier: Apache-2.0
%%
%% Copyright 2026 alexvyber <95688435+alexvyber@users.noreply.github.com>
%%
%% Licensed under the Apache License, Version 2.0 (the "License");
%% you may not use this file except in compliance with the License.
%% You may obtain a copy of the License at
%%
%%     http://www.apache.org/licenses/LICENSE-2.0
%%
%% Unless required by applicable law or agreed to in writing, software
%% distributed under the License is distributed on an "AS IS" BASIS,
%% WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
%% See the License for the specific language governing permissions and
%% limitations under the License.
%%
%% %CopyrightEnd%
-->

# Isolated emulator coverage

Run these opt-in targets from `erts/emulator/test` in a trusted OTP
checkout. Use a disposable Linux build host or container with a private
home, no external network access during execution, and room for an OTP
build, profiles and a SQLite database. The runner starts new processes.
It does not provide an OS sandbox.

The measured configuration is Linux x86-64 JIT with Clang and LLVM 19.
Use matching `clang`, `clang++`, the Clang profiling runtime, `llvm-cov`,
`llvm-profdata` and `llvm-readelf`. The linker must generate ELF build IDs.
Install Git, GNU Make, the normal OTP build dependencies, and Python 3.11+
with SQLite. The test target also needs Python's `coverage` package.

## Run a campaign

```sh
export WORK=$(mktemp -d)
make coverage-build OTP_REV=d7a1f7dd393ae7aa3ff1c86885d73fc75220fc7a JOBS=6
make -s coverage-classify
make coverage-test
make coverage-run TEST=beam_SUITE:heap_sizes
make coverage-run SUITE=beam_SUITE JOBS=2
make coverage-query
```

`OTP_REV` must resolve in the local repository and defaults to HEAD.
`coverage-build` creates a detached Git worktree in `$WORK/otp`, builds
the instrumented emulator and supporting OTP applications, and writes
`build.log` and `build.json`. Use a fresh directory for a different build.
The build uses OTP's compiler server. The measured VMs run separately
with two schedulers, one async thread and no distributed node.

## Inspect eligibility

`coverage-classify` reads the measured inventory and compiles the suites.
It prints the input directory, classification digest and disposition counts.
It never starts a Common Test case or opens the measurement index. Inspect
`$WORK/inputs-*/classification.json` for the decision and reason for each
previously unclassified ID, `inventory.json` for spec and group membership,
and `calls.json` for the compiled call graph. Each invocation has a new
inputs directory. Classification requires a completed build.

The expanded policy applies to the OTP revision in the example. Earlier
pilot behavior remains available on other revisions. Use a fresh campaign
when changing engine versions. The existing inventory rules keep groups,
sequences, parallel cases, repeats, cross-suite state, and cases skipped
in all specs out of the expanded pool. For example, `a_SUITE` starts timers
that `z_SUITE` checks later.

| Decision on the 1,328 review cases | IDs |
| --- | ---: |
| Eligible for a private VM | 725 |
| Native fixtures required | 260 |
| External runtime or VM control | 140 |
| Unresolved dynamic call | 65 |
| Resource limits or stress inputs | 50 |
| Peer node required | 48 |
| Unverified module dependency | 31 |
| Ambiguous selector | 4 |
| Missing function definition | 3 |
| Benchmark | 2 |

The scanner reads abstract code from compiled BEAMs. It follows calls,
captured functions and literal module/function/argument lists from the
testcase, metadata callbacks, setup, teardown and on-load functions.
Testcase-specific callback clauses for other literal names are excluded.
Guards and wildcard clauses are treated as possible paths. The first
blocking dependency supplies the reason. The policy also records reviewed
library boundaries, resource-intensive cases and suite-wide prerequisites.
Generated variants use the emulator Makefile's module names and compiler
options. The source checkout stays unchanged.

Eligibility is a scheduling decision. Static analysis cannot establish
independence for arbitrary Erlang code, runtime-generated calls, implicit
ordering assumptions or all side effects. Run trusted inputs in an isolated
environment with read-only sources, no host services and resource limits.
A classified case can still fail, skip or time out. Only verified successful
attempts enter the hit index.

## Run and distribute eligible cases

Select one of `TEST=module:case`, `SUITE=module` or `ALL=1`. Explicit
selectors reject ineligible matches. `ALL=1` selects the 725 newly
eligible IDs plus the original 12 `beam_SUITE` cases. To divide the work,
build in independent work directories and run `coverage-classify` on
each host. Confirm the same measured revision and classification digest.
Supply that digest to both workers as `PLAN_SHA256`.

```sh
# On the first host
make coverage-run ALL=1 SHARD=1/2 PLAN_SHA256="$digest" JOBS=4 TIMEOUT=600 RETRIES=1
# On the second host
make coverage-run ALL=1 SHARD=2/2 PLAN_SHA256="$digest" JOBS=6 TIMEOUT=600 RETRIES=1
```

`SHARD=i/n` selects every nth sorted eligible ID starting at the one-based
position i. The two example workers own 369 and 368 cases. Each writes
`assigned.json` alongside its classification and records its shard in
the build manifest. Keep each SQLite file and source tree together.
Compare test IDs across workers. Point IDs, binaries, counters and idle
controls belong to their own build.

Each test gets two attempts in fresh VMs with private working, log, home,
temporary and profile directories. Two idle controls run on each worker.
The runner checks the actual group path and execution identity, including
the expected Common Test default callbacks for suites that omit both
suite callbacks. The coordinator bounds outstanding LLVM results by
`JOBS` so completed profiles cannot accumulate across the whole queue.

Use `JOBS` for concurrent workers (default 1), `TIMEOUT` for the VM
deadline in seconds (default 180, or 600 for `binary_SUITE:bad_terms`), and `RETRIES` for additional rounds
of incomplete attempts (default 0). The coordinator holds an exclusive
lock. Repeat the same command to resume. Successful attempts are reused.
Failures, skips, timeouts and interruptions remain in `runs` and contribute no hits.
The command fails if requested measurements remain incomplete.

### Rechecking incomplete cases

Use a fresh campaign with the same instrumented VM and boot files when
the engine has changed. Leave earlier evidence intact. Run the selectors
in the new campaign. They share its two idle controls.

```sh
make coverage-run TEST=binary_SUITE:bad_terms
make coverage-run TEST=module_info_SUITE:info
make coverage-run TEST=prim_eval_SUITE:ERL-365
```

The runner doubles the four-minute Common Test timetrap only for
`binary_SUITE:bad_terms`. An explicit `TIMEOUT` still limits the whole VM.
The compiler retains options for `module_info_SUITE`, which inspects its
own compile metadata. Other inputs keep deterministic compilation.
The scanner derives quoted log labels from exported Erlang atoms with
the same `~tw` format as Common Test. Hook events still require the
original unquoted name. The manifest records these settings and the
hashes of the compiled inputs.

See the [combined explorer](../coverage_explorer/README.md#combined-coverage)
to view new complete pairs alongside the original shards.

## Query the index

```sh
make -s coverage-query TEST=beam_SUITE:packed_registers VIEW=filtered
make -s coverage-query FUNCTION=erts_heap_sizes
make -s coverage-query SOURCE=erl_gc.c:364
make -s coverage-query GAPS=1 SOURCE=erl_gc.c:364
```

The default query summarizes the campaign. Detailed queries write one
JSON object per line. `FUNCTION` matches a substring of the LLVM symbol,
including mangled C++ names. `SOURCE` takes a filename or path suffix
and starting line. A reverse lookup with a null test has no matching
observation. `GAPS=1` returns sites absent from every successful test run
in this database. An unobserved outcome may be unreachable on this build.

| View | Meaning |
|---|---|
| `raw` | Positive execution counts for each successful attempt |
| `repeatable` | Points observed in both attempts for that test |
| `filtered` | Repeatable points absent from both idle controls |

Raw profiles include boot, Common Test, fixtures, background activity
and shutdown. A control can share genuine test work or miss incidental
activity. The filtered set is a heuristic. A hit does not establish that
the test asserts the behavior at that site.

## Inspect and validate results

`$WORK/index.sqlite` contains the build manifest, case IDs and dispositions,
attempts, native points and positive hits. The `runs.folder` column locates
each attempt's logs, hook events and LLVM files under `$WORK`. Each
`inputs-*` directory contains the full combined inventory and compiled
suite inputs. Keep the worktree and results together for inspection.

An accepted attempt must have the expected VM, PID, successful single
case, suite callbacks, group path, CT footer and exactly one nonempty
profile. The LLVM binary ID and entire counter set must agree with the
campaign. Ingestion uses one transaction per accepted attempt.

Function identity includes the owning source file, LLVM symbol and
definition span. A branch point adds its ordinal, physical file and
span, expansion indices and true or false outcome. The scope covers
instrumented functions defined in `.c` and `.cpp` files under
`erts/emulator/{beam,drivers,sys,nifs}` linked into the measured emulator.
Conditions expanded from headers keep their physical sites. Header-defined
functions, separate libraries and executables, emitted JIT instructions
and compiler-folded conditions are outside this measure.

`coverage-test` targets the pinned build in the example. It checks the
Python engine's statement and branch coverage and the Erlang scanner,
observer and idle suite's executable lines and clauses. Tests check all
classification decisions, partitioning and resume behavior, compile a
C/C++ fixture, and run a real idle control, generated variants, a suite
with framework callbacks, and a measured `beam_SUITE:heap_sizes` probe.
