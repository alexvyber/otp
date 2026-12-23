<!--
%%
%% %CopyrightBegin%
%%
%% SPDX-License-Identifier: Apache-2.0
%%
%% Copyright Ericsson AB 2020-2025. All Rights Reserved.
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

Testing Erlang/OTP
==================

Before you start testing you need to have the Erlang release which you
are going to test in your path. See [$ERL_TOP/HOWTO/INSTALL.md][] for
instructions on how to build an Erlang release.

*NOTE*: This instructions may vary for different versions of Erlang/OTP,
so make sure to read the instructions for the version that you are testing.

Short version
-------------
Move to the top directory of the Erlang release you want to test, for example:
cd $HOME/git/otp

```bash
export ERL_TOP=`pwd`            # Define where the build root is
./configure && make             # Build all of Erlang/OTP
make test                       # Test all of Erlang/OTP
```

The tests will take a long time to finish and will print a lot of logs to the
console even if tests pass. A full run takes close about 6 hours on a relatively
modern machine. See [Running tests while developing][] for details on how to run
only a subset of the tests.

Where are the tests
-------------------

There are a lot of tests which test Erlang/OTP (as of 2012 about 12000) and
they are located in different places throughout the source tree. Below is a list
of the places where you can expect to find tests:

* $ERL_TOP/lib/AppName/test/
* $ERL_TOP/erts/test/
* $ERL_TOP/erts/emulator/test/
* $ERL_TOP/erts/epmd/test/

Inventory the emulator tests
----------------------------

From the top of a trusted source tree, run GNU Make with an installed
Erlang/OTP on your path. These targets work before configuring OTP. They
use `escript`, Common Test, the standard library `json` module, and the
headers used by the suites, including EUnit and Syntax Tools.

```bash
make -s -C erts/emulator/test inventory > emulator.json
make -s -C erts/emulator/test inventory INVENTORY_SPEC=emulator_bench.spec
make -s -C erts/emulator/test inventory INVENTORY_SPEC=all > all-emulator.json
make -s -C erts/emulator/test inventory-test
```

`inventory` prints one JSON document for `emulator.spec` by default.
Use `INVENTORY_SPEC` to select another `emulator*.spec` file from the same
directory. For example, the benchmark spec explicitly selects groups
that a suite may omit from `all/0`. The legacy `.spec.win` format is
outside the scope of this tool.

The inventory reads the Makefile module lists, including generated
variants, and preprocesses the original sources. It evaluates discovery
expressions in `all/0`, `groups/0` and their helpers. It does not load the
suites, invoke setup or teardown, or run test cases.

In schema 1, each item in `suites` names its source, variant, exported
setup and teardown callbacks, discovery status and ordered `cases`.
A case ID is an array containing the suite module, outermost-to-innermost
group names, testcase name and one-based occurrence within that path.
For example, one test in `port_trace_SUITE` has two distinct IDs.

```json
[
  ["port_trace_SUITE", ["legacy_pre_post"], "port_specs", 1],
  ["port_trace_SUITE", ["dynamic_pre_post"], "port_specs", 1]
]
```

`order` is the declaration order within the selected suite. Group entries
record serial, parallel or sequence execution and the original properties.
A group with `{repeat,50}` has a single set of case rows with a repeat
property of 50. `case_count` includes cases with explicit spec skips.
`skipped_cases` counts these rows once each. Their `skip_reasons` come
from the top-level `skip_rules`.

### Finding cases outside the default plan

`INVENTORY_SPEC=all` includes each modern spec's plan in `reports`.
The combined `case_index` lists each distinct ID once with the names of
the specs that select it. Its length is the combined `case_count`.
Look up the individual plans for order and skip reasons. For instance,
the smoke spec selects `float_SUITE:cmp_integer` directly, while the
default plan runs it under the `comparison` group.

When all plans resolve, `unselected` lists two sets for each module.

* `group_cases` contains IDs from declared groups that no spec reaches,
  even as a subgroup. For example, `port_bif_SUITE` declares a
  `command_e` group but omits it from `all/0`.
* `other_exports` lists remaining exported one-argument functions after
  accounting for cases and suite callbacks. These include helpers and
  potential test cases that need manual review.

Neither set contributes to `case_count`. This command only reports
what it finds. It leaves suite declarations and test selections unchanged.

This is a plan for the host and preprocessor environment used for discovery.
Runtime hooks, setup, randomization and conditions can change what runs.
Unsupported helpers or group forms and missing dependencies produce an
`unresolved` suite with a reason. The `unresolved` count includes these
suites and `unmatched_skip_rules` that apply to no selected case, summed
across plans in combined mode. Either condition causes a nonzero exit.
Invalid inputs, including an unlisted suite file in an all-suites scan,
can fail before a report is available. Always check the exit status.

### Verifying the inventory

`inventory-test` uses EUnit and Erlang `cover` in a separate VM. It
fails if any executable line, function or function clause of
`emulator_inventory` goes uncovered. It also checks the Makefile lists
against the suite files, compiles suites and generated variants, and
compares the plans to compiled discovery callbacks and Common Test group
expansion. Temporary variant sources are removed after compilation.

Use OTP 30 for a full comparison. With OTP 29, the inventory still scans
every suite, but the compiled comparison omits `binary_SUITE` and
`bitops_SUITE` because those modules use newer BIFs. This check measures
the inventory tool. It does not measure emulator runtime coverage.

Measure emulator tests with LLVM
--------------------------------

The [native coverage runner](../erts/emulator/test/native_coverage/README.md)
builds an instrumented Linux JIT emulator, reads the inventory from the
measured revision, and records per-test C/C++ function entries and
branch outcomes. Run `make -s coverage-classify` from the emulator test
directory with `WORK` set to the completed build. Inspect each decision
before distributing eligible cases with `ALL=1` and `SHARD=i/n`.

The [coverage explorer](../erts/emulator/test/coverage_explorer/README.md)
reads a campaign's SQLite index and matching source tree. Use it to
trace a test to individual C/C++ branch outcomes, find tests reaching
a source location, inspect idle counts and compare campaigns.

Writing tests
-------------

All tests are [common_test][] suites and follow the same pattern as all
[common_test][] suites. However, a couple of corner cases are
handled by a test wrapper called `ts`. `ts` allows the test writer to put
`Makefile.src` and `Makefile.first` files in the [data_dir][] and a special
directory called `all_SUITE_data`.

`Makefile.first` is run before any other Makefile and is typically used to
generate .hrl files which are needed by other test suites. At the moment only
the erl_interface tests use this feature and it should remain that way.

`Makefile.src` is configured to a `Makefile` using the `variables` created when
[configuring the tests][]. These `Makefile`s are later run by the test suite
to compile whatever platform specific code the tests need to run.

Running tests while developing
------------------------------

The `make test` command works when the current directory contains a directory
called test and in the root directory of the source code tree.

Below are some examples that illustrate how `make test` can be
used:

```bash
# ERL_TOP needs to be set correctly
cd /path/to/otp
export ERL_TOP=`pwd`

# Build Erlang/OTP
#
# Note that make test will only compile test code except when
# make test is executed from $ERL_TOP.
./otp_build setup -a

# Run all test suites for an application
(cd $ERL_TOP/lib/asn1 && make test)
make asn1_test

# Run a test suite (The ARGS variable is passed to ct_run)
(cd $ERL_TOP/lib/stdlib && make test ARGS="-suite ets_SUITE")
make stdlib_test ARGS="-suite ets_SUITE"

# Run a test case
(cd $ERL_TOP/erts/emulator && make test ARGS="-suite binary_SUITE -case deep_bitstr_lists")
make emulator_test ARGS="-suite binary_SUITE -case deep_bitstr_lists"

# Run all tests
#
# When executed from $ERL_TOP, "make test" will first release and
# configure all tests and then attempt to run all tests with `ts:run`.
# This will take several hours.
(cd $ERL_TOP && make test)
```

For more examples see [DEVELOPMENT.md](DEVELOPMENT.md)

Releasing tests
---------------

When not testing in the source tree, you first need to release all tests.
The easiest way to do this is to use `otp_build` like this:

```bash
export ERL_TOP=`pwd`; ./otp_build tests
```

This will release all tests in Erlang/OTP to `$ERL_TOP/release/tests/`. If you
want to change the directory where the tests are released to use the `TESTROOT`
environmental variable.

In the `$TESTROOT` you should now see *_test folders. These folders contain
everything needed to test Erlang/OTP and are platform independent; if you are
testing Erlang on multiple platforms you just have to release on one and copy
the tests to all other platforms.

### Releasing cross tests

For releasing tests in a cross compilation environment see [$ERL_TOP/HOWTO/INSTALL-CROSS.md][].

Configuring and Running tests
-----------------------------

Running tests is done by first navigating to the `$TESTROOT/test_server` folder
created when you released the tests and then start `erl` in that directory. The
emulator flags specified will be used in the test runs. For example, if you want
to test using async threads you have to supply `+A 10` to `erl` when you start it.

To configure and run the tests `ts` is used. `ts` is a wrapper module to
[common_test][] which takes care of configuration and build issues before
[common_test][] is started.

`ts` has a lot of special options and functions which can be useful when
testing Erlang/OTP. For a full listing issue `ts:help()` in the erlang shell.

### Configuring the test environment

Before running released tests you have to install them on the target system.
Installing the tests is done by calling `ts:install().` in the Erlang shell
which you intend to test from. `ts:install()` is basically a wrapper to a
configure script and some Erlang code which figures out what your system looks
like and what kind of emulator you are testing with. `ts:install()` can also
take some arguments if necessary, see `ts:help()` for details.

All variables created by `ts:install()` are found in
`$TESTROOT/test_server/variables`.

### Running the tests

To run all test suites go to `$TESTROOT/test_server` fire up an Erlang shell and type:

```erlang
ts:run().
```

Note that running all tests will require several hours, so you may want to run
the test cases for a single application

```erlang
ts:run(Application, [batch]).
```

or even part of the test suite for an application, for example

```erlang
ts:run(emulator, bs_construct_SUITE, [batch]).
```

to run the tests in the `bs_construct_SUITE` module (testing construction of
binaries using the binary syntax).

It is also possible to run a single test case by the specifying the module name and a function name:

```erlang
ts:run(emulator, bs_bincomp_SUITE, byte_aligned, [batch]).
```

Run `ts:help().` for more information.

As of R14B02 it is also possibly to start all tests but the erl_interface tests
by invoking Common Test directly from the released applications test directory,
i.e.

```bash
cd $TESTROOT/test_server
$ERL_TOP/bin/ct_run -suite ../compiler_test/andor_SUITE -case t_orelse
```

Running [ct_run][] from the command line still requires you to do the
`ts:install()` step above.

Examining the results
---------------------

Open the file `$ERL_TOP/release/tests/test_server/index.html` in a web browser. Or open
`$ERL_TOP/release/tests/test_server/suite.log.latest.html` when a test suite is running to
examine the results so far for the currently executing test suite.


Run tests with Address Sanitizer
--------------------------------

First build emulator with `asan` build target.
See [$ERL_TOP/HOWTO/INSTALL.md][].

Set environment variable `ASAN_LOG_DIR` to the directory
where the error logs will be generated.

```bash
export ASAN_LOG_DIR=$TESTROOT/test_server/asan_logs
mkdir $ASAN_LOG_DIR
```

Set environment variable `TS_RUN_EMU` to `asan`.

```bash
export TS_RUN_EMU=asan
```

Then run the tests you want with `ts:run` as [described above](#running-the-tests).
Either inspect the log files directly or use the script at
`$ERL_TOP/erts/emulator/asan/asan_logs_to_html` to read all log files
in `$ASAN_LOG_DIR` and distill them into one html page
`asan_summary.html`. Repeated reports from the same memory leak will
for example be ignored by the script and make it easier to analyze.


Run tests with Valgrind
-----------------------

First make sure [valgrind][] is installed, then build OTP from source
and build the emulator with `valgrind` build target. See
[$ERL_TOP/HOWTO/INSTALL.md][].

Set environment variable `VALGRIND_LOG_DIR` to the directory
where the valgrind error logs will be generated.

```bash
export VALGRIND_LOG_DIR=$TESTROOT/test_server/vg_logs
mkdir $VALGRIND_LOG_DIR
```

Set environment variable `TS_RUN_EMU` to `valgrind`.

```bash
export TS_RUN_EMU=valgrind
```

Then run the tests you want with `ts:run` as [described above](#running-the-tests)
and inspect the log file(s) in `$VALGRIND_LOG_DIR`.


   [ct_run]: http://www.erlang.org/doc/man/ct_run.html
   [ct hook]: http://www.erlang.org/doc/apps/common_test/ct_hooks_chapter.html
   [$ERL_TOP/HOWTO/INSTALL.md]: INSTALL.md
   [$ERL_TOP/HOWTO/INSTALL-CROSS.md]: INSTALL-CROSS.md#testing-the-cross-compiled-system
   [common_test]: http://www.erlang.org/doc/man/ct.html
   [data_dir]: http://www.erlang.org/doc/apps/common_test/write_test_chapter.html#data_priv_dir
   [configuring the tests]: #configuring-the-test-environment
   [valgrind]: https://valgrind.org
   [Running tests while developing]: #running-tests-while-developing

   [?TOC]: true
