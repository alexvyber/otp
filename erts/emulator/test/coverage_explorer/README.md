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

# BEAM native coverage explorer

Explore [isolated emulator coverage](../native_coverage/README.md) in a browser.
Use the same trusted measurement directory as the runner. The explorer reads
the existing SQLite index and source tree. It never invokes a build, starts
a VM, modifies an index, or runs a test case.

## Start the explorer

Use Python 3.11+ with SQLite and Node.js 22+ with npm. From this directory,
install the pinned dependencies and build the browser assets once.

```sh
npm ci --ignore-scripts
npm run build
python3 -B serve.py --root "$WORK"
```

Open [the local explorer](http://127.0.0.1:8765/). The server binds to
IPv4 loopback. Change the port with `--port`. For a remote server, run
this command on the client and keep the SSH session open.

```sh
ssh -N -L 127.0.0.1:8765:127.0.0.1:8765 user@measurement-host
```

The server has no login or TLS. Keep it on a trusted host. Serve only
trusted campaign directories. All browser assets including Monaco, its
worker and the font are local. SQLite connections use read-only mode
and query-only transactions. A read-only filesystem mount also works.

### Campaigns

Pass one `WORK` directory or the parent of several uniquely named
directories. Each campaign needs `index.sqlite` and the matching
`otp/` checkout at its measured revision. Source paths are relative to
that checkout. Use the original tree, including generated headers.
The explorer cannot detect edits made to source after a measurement.

The campaign list and the active view refresh every minute or on request.
The server caches the requested groups, their members and up to two
other indexes. A change to an index file's
identity, size or modification time invalidates the cached data. Memory
use grows with positive per-run counts, points and measured tests.

### Combined coverage

Pass one or more explicit lists of physical campaign directories. The first
group opens by default. Keep the original indexes and source trees intact.

```sh
python3 -B serve.py --root "$CAMPAIGNS" \
  --combine combined=first,second,recheck \
  --combine repaired=first,recheck
```

All members must have the same source commit, OTP runtime, case IDs, specs
and dispositions. VM hashes may differ between shards. A site counts once
in the denominator if any member instruments it. Matching uses the native
identity described below, including the branch side. Use the same source
revision and retain matching generated files. When several indexes contain
a path, the source viewer opens the first member containing it.

Each test uses evidence from one campaign. A pair of successful attempts
can replace one successful attempt from the same VM binary. Two competing
complete pairs, two partial pairs or overlapping hits from different VM
binaries are rejected. Keep pilots with overlapping tests out of the group.
A test with no accepted run contributes no hits. The combined run counts
include selected histories and each campaign's controls. The original
campaigns retain the full attempt history.

Both-runs matching happens inside each pair. The idle filter uses that
pair's own campaign and requires two controls per member. The inspector
shows each applicable baseline and the test's campaign. A site absent on
that build has no observation. A unique hit belongs to exactly one test
ID in the selected mode and campaign. An individual test may hit that
site many times.

## Explore the results

* **Overview** shows distinct function entries and branch outcomes,
  inventory progress, incomplete runs and the largest gaps by physical
  source. Select a test or file to investigate. When a second campaign
  exists, compare reached sites across matching source identities.
  Matching uses the full function and branch spans, symbol, outcome,
  ordinal and expansion indices. Sites that moved appear as added or
  removed. Changes may reflect different test sets, compilers or builds.
* **Source** opens the C/C++ location, including conditions in headers.
  Use **Find sites** for a symbol or `file:line` across the entire index.
  Select an instrumented line with a click or Enter. Use the site selector
  to distinguish conditions on the same line. Green, amber and red indicate
  all, some or none of that line's indexed points were reached. The gap
  arrows cycle through missing points in source order. The inspector
  lists raw counts for every measured case and both idle controls.
  A check mark identifies cases matching the current mode. Select a case to
  visit its test page.
* **Tests** searches full Common Test identities and dispositions. Select
  a test to inspect spec selections, attempts, elapsed times and the list
  of sites reached. Choose **Unique hits** to sort by exclusive sites and
  restrict the list to that test's unique functions and branch outcomes.
  Open a site to see that test's raw counts side by side
  for both outcomes. The URL retains the campaign, mode, point and selected
  case. Point and case IDs are local to the campaign.
* **Matrix** groups sites by owning directory, implementation file or
  function. Switch between function entries and branch outcomes. Color
  shows the fraction of a column reached by a test. Numbers count distinct
  points. Select a nonzero cell to open its first matching site or a row
  label to open the test. The heat map uses a canvas with keyboard-accessible
  buttons over each cell.
* **Gaps** ranks native functions by missing sites, then missing fraction
  and source identity. Choose branch outcomes or function entries to
  change the ranking. Open a function for the exact missing sites, then
  select a site to inspect source. Separate lists show sites with zero
  or one matching test. Filter by function
  entry, either outcome, symbol or source location. An absent observation
  may reflect an unmeasured test or an unreachable condition on this build.

### Evidence

| Mode | A site matches a test when |
| --- | --- |
| Either run | At least one successful attempt has a positive count |
| Both runs | Both successful attempts have positive counts |
| Excluding idle | Both attempts reach it and neither successful control does |

Zero means the run succeeded and the point had no hits. A dash means no
successful run for that attempt or a site absent from that build. Failed, skipped and interrupted attempts
never contribute hits. Incomplete cases have no two-run totals. The idle
filter requires two successful controls. Raw counts include startup,
fixtures, background activity and shutdown. Idle filtering is a heuristic.
Even a repeatable observation does not prove that the case asserts the
behavior. Coverage describes the linked, instrumented sites in this build.

## Verify the explorer

Run from this directory after building the assets. The Python unit tests
use the runner's schema in temporary synthetic campaigns. Install Python's
`coverage` package for the backend coverage gate. Browser tests use an
installed Chromium executable. They start their own fixture server.

```sh
python3 -m coverage run --branch --source=explorer,serve -m unittest -v test_explorer
python3 -m coverage report -m --fail-under=100
npm test
CHROMIUM=/usr/bin/chromium npm run test:browser
```

The two 100% gates cover the Python data and HTTP modules and the pure
TypeScript model. Browser tests exercise the React views, Monaco and the
canvas separately. For a completed, idle campaign, compare every test and
point with the runner's SQL views and check every inspector count and
physical source span.

```sh
CAMPAIGN="$WORK" python3 -B -m unittest -v test_campaign
```

To independently check a finished union, supply all its input directories
in order. The check builds a test mask for each site directly from SQL rows
and compares every mask, assignment and per-test unique count in all modes.
It expects a complete pair per eligible test, including any rechecks.

```sh
CAMPAIGN_SET="$CAMPAIGNS/first:$CAMPAIGNS/second:$CAMPAIGNS/recheck" \
  python3 -B -m unittest -v test_campaign.CombinedTests
```

To include the end-to-end OTP 30 `beam_SUITE` check, start the explorer
against a single completed 12-case campaign and run the following command.
It uses `heap_sizes` at `erl_gc.c:364` and `put_list_dealloc` at `big.c:1884`.
Those locations are specific to this revision.

```sh
CHROMIUM=/usr/bin/chromium BEAM_URL=http://127.0.0.1:8765/ npm run test:browser
```

For the full OTP 30 campaign, set `COMBINED_URL` to an explorer serving
`combined` with 737 complete tests, six controls and the three repaired
tests in `otp30-recheck`. The check navigates from a unique hit to the
source, verifies each repaired pair, pages through ranked gaps and checks
all three evidence modes. Both live checks can run against one server.

```sh
COMBINED_URL=http://127.0.0.1:8765/ \
BEAM_URL='http://127.0.0.1:8765/#overview?build=otp30-linux-x86_64' \
npm run test:browser
```
