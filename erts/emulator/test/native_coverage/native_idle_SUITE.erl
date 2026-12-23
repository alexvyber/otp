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
%% Control for the ungrouped beam_SUITE cases. Reuse its real callbacks.
-module(native_idle_SUITE).
-export([suite/0, all/0, init_per_suite/1, end_per_suite/1, idle/1]).

suite() -> beam_SUITE:suite().
all() -> [idle].
init_per_suite(Config) -> beam_SUITE:init_per_suite(Config).
end_per_suite(Config) -> beam_SUITE:end_per_suite(Config).
idle(_) -> ok.
