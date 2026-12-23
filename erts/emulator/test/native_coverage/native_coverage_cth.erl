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
%% Record what Common Test actually ran independently of the selector.
-module(native_coverage_cth).
-export([run/5, id/1, init/2, pre_init_per_testcase/4, post_end_per_testcase/5]).

run(Dir, Log, Suite, Name, Multiplier) ->
    %% One trusted inventory selector per fresh VM. Reuse an instrumented
    %% module during the hook self-test instead of replacing its cover code.
    Module = list_to_atom(Suite),
    {module,Module} = code:ensure_loaded(Module),
    {Ok,Failed,{User,Auto}} =
        ct:run_test([{dir,Dir}, {suite,Module},
                     {testcase,list_to_existing_atom(Name)}, {logdir,Log},
                     {multiply_timetraps,list_to_integer(Multiplier)},
                     {auto_compile,false}, {enable_builtin_hooks,false},
                     {ct_hooks,[{?MODULE,filename:join(Log, "events.jsonl")}]}]),
    Result = #{pid => list_to_integer(os:getpid()),
               otp => list_to_binary(erlang:system_info(otp_release)),
               erts => list_to_binary(erlang:system_info(version)),
               flavor => erlang:system_info(emu_flavor),
               counts => [Ok,Failed,User,Auto]},
    ok = file:write_file(filename:join(Log, "result.json"), json:encode(Result),
                         [exclusive]).

id(_) -> ?MODULE.
init(_, File) -> {ok,File}.

pre_init_per_testcase(Suite, Name, Config, File) ->
    event(File, start, Suite, Name, Config),
    {Config,File}.

post_end_per_testcase(Suite, Name, Config, Result, File) ->
    event(File, finish, Suite, Name, Config),
    {Result,File}.

event(File, Phase, Suite, Name, Config) ->
    Leaf = proplists:get_value(tc_group_properties, Config, []),
    Parents = proplists:get_value(tc_group_path, Config, []),
    %% CT adds this synthetic suite property when ct_framework supplies
    %% both suite callbacks. Do not ignore actual group properties.
    Path = [proplists:get_value(name, G) || G <- lists:reverse([Leaf|Parents]),
                                           G =/= [], G =/= [{suite,Suite}]],
    Row = #{phase => Phase, suite => Suite, testcase => Name, groups => Path},
    ok = file:write_file(File, [json:encode(Row), $\n], [append]).
