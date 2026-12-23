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

Select one of `TEST=module:case`, `SUITE=module` or `ALL=1`. The latter
means all reviewed, eligible cases. The initial allowlist contains the
12 ungrouped cases in `beam_SUITE`. The index also accounts for all other
IDs. They can require review, group fixtures, sequencing, parallel
execution, repeats or cross-suite state. For example, `a_SUITE` starts
timers that `z_SUITE` checks later. The index retains each spec's skip
reasons. A case skipped in every spec is ineligible.

The runner compiles the original suite and hook against the measured
revision. It exposes the original assembly fixtures through a data
directory link. Each test gets two attempts in fresh VMs with private
working, log, home, temporary and profile directories. Two idle controls
per campaign use the same Common Test suite hook and suite callbacks.
Each VM runs one case. A separate observer records the actual group path,
case start and finish.

Use `JOBS` for concurrent workers (default 1), `TIMEOUT` for the VM
deadline in seconds (default 180), and `RETRIES` for additional rounds
of incomplete attempts (default 0). The coordinator holds an exclusive
lock. Repeat the same command to resume. Successful attempts are reused.
Failures, skips, timeouts and interruptions remain in `runs` and contribute no hits.
The command fails if requested measurements remain incomplete.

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

`coverage-test` requires the completed build. It checks the Python
engine's statement and branch coverage and the Erlang observer and idle
suite's executable lines and clauses. Tests include a compiled C/C++
fixture with known outcomes, a real Common Test control and a measured
`beam_SUITE:heap_sizes` probe.
