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
"""Build the measured VM in a fresh detached OTP worktree."""

import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess

HERE = Path(__file__).resolve().parent
TEST = HERE.parent
ROOT = TEST.parents[2]
FLAGS = "-fprofile-instr-generate -fcoverage-mapping -fprofile-update=atomic"
CONFIGURE = ["./configure", "--enable-jit", "--enable-builtin-zlib", "--without-javac",
             "--without-wx", "--without-odbc", "--without-ssl"]
MAKE_FLAGS = [
    "OTP_SMALL_BUILD=true",
    "ERLANG_APPLICATIONS=parsetools syntax_tools eunit xmerl tools common_test runtime_tools inets",
    "ARCHCFLAGS=$(if $(findstring /erts/emulator,$(CURDIR)),"
    "$(if $(findstring pcre2_match.c,$<),," + FLAGS + "))",
    "CS_LDFLAGS=$(LDFLAGS) -fprofile-instr-generate",
    "PROFILE_LDFLAGS=-fprofile-instr-generate",
]


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def environment(folder):
    return dict(PATH=os.environ["PATH"], HOME=str(folder), TMPDIR=str(folder),
                LC_ALL="C", ERL_CRASH_DUMP="/dev/null", LLVM_PROFILE_FILE="/dev/null")


def build(work, revision, jobs):
    tree = work / "otp"
    work.mkdir(parents=True, exist_ok=True)
    commit = subprocess.check_output(
        ["git", "-C", ROOT, "rev-parse", "--verify", "--end-of-options",
         revision + "^{commit}"], text=True).strip()
    if tree.exists():
        raise ValueError("Choose a fresh WORK directory")
    subprocess.run(["git", "-C", ROOT, "worktree", "add", "--detach", tree, commit],
                   check=True)
    env = dict(environment(work), CC="clang", CXX="clang++",
               ERL_FLAGS="+S 4:4 +A 1", ERLC_USE_SERVER="true",
               ERLC_SERVER_ID="coverage" + str(os.getpid()))
    with (work / "build.log").open("x") as log:
        subprocess.run(CONFIGURE, cwd=tree, env=env, stdout=log,
                       stderr=subprocess.STDOUT, check=True)
        compile_vm(tree, env, jobs, log, commit)


def compile_vm(tree, env, jobs, log, commit):
    subprocess.run(["make", "-j" + str(jobs), *MAKE_FLAGS], cwd=tree, env=env,
                   stdout=log, stderr=subprocess.STDOUT, check=True)
    binary, = tree.glob("bin/*/beam.smp")
    manifest = dict(commit=commit, binary=str(binary.relative_to(tree)),
                    sha256=digest(binary), boot=digest(tree / "bin/start.boot"),
                    platform=platform.platform(), flags=MAKE_FLAGS, configure=CONFIGURE,
                    tools={tool: subprocess.check_output([tool, "--version"], text=True).strip()
                           for tool in ("clang", "clang++", "llvm-cov", "llvm-profdata")})
    (tree.parent / "build.json").write_text(json.dumps(manifest, indent=2) + "\n")
