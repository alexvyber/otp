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
%%
%% Run in a separate VM. Fixtures below are Erlang forms, not suite files
%% that Common Test could discover during an ordinary emulator test run.
-module(emulator_inventory_tests).
-mode(compile).
-include_lib("eunit/include/eunit.hrl").
-export([main/1]).

main(Modules) ->
    File = "inventory/emulator_inventory.erl",
    {ok,Mod,Bin} = compile:file(File, [binary,report,warnings_as_errors,{d,'TEST'}]),
    {module,Mod} = code:load_binary(Mod, File, Bin),
    Tests = {timeout,120,fun() -> real_suites(Modules) end},
    case eunit:test([?MODULE,Tests], [verbose]) of
        ok -> ok;
        error -> halt(1)
    end.

%% Keep this independent of how the inventory expands groups.
real_suites(Modules) ->
    Default = scan("emulator.spec", Modules),
    ?assertEqual(Default, scan("emulator.spec", lists:reverse(Modules))),
    #{suites := Suites} = Default,
    Originals = [S || #{variant := original} = S <- Suites],
    Variants = [S || #{variant := Kind} = S <- Suites, Kind =/= original],
    Files = lists:sort([binary_to_list(F) || #{source := F} <- Originals]),
    %% A previously built tree can contain generated .erl files too.
    Generated = [atom_to_list(M) ++ ".erl" || #{suite := M} <- Variants],
    ?assertEqual(Files, lists:sort(filelib:wildcard("*_SUITE.erl") -- Generated)),
    ?assertEqual(105, length(Originals)),
    ?assertEqual(10, length([ok || #{variant := no_opt} <- Variants])),
    ?assertEqual(7, length([ok || #{variant := stripped_types} <- Variants])),
    lists:foreach(fun(#{source := F,cases := Cs}) ->
        [Base] = [C || #{source := Source,cases := C} <- Originals, Source =:= F],
        ?assertEqual(paths(Base), paths(Cs))
    end, Variants),
    ?assertEqual(12, length(cases(beam_SUITE, Default))),
    ?assertEqual(42, length(cases(port_trace_SUITE, Default))),
    ?assertEqual(14, maps:get(skipped_cases, Default)),
    Skips = [C || #{skip_reasons := [_|_]} = C <- cases(hash_SUITE, Default)],
    ?assertEqual(14, length(Skips)),
    lists:foreach(fun(C) ->
        ?assertMatch(#{groups := [#{name := phash2_benchmark}],
                       skip_reasons := [<<"Benchmark only">>]}, C)
    end, Skips),
    ?assertEqual(3, length([ok || #{testcase := upgrade} <- cases(nif_SUITE, Default)])),
    ?assertEqual(case os:type() of {win32,_} -> 0; _ -> 10 end,
                 length(cases(os_signal_SUITE, Default))),
    ?assertEqual(false, code:is_loaded(beam_SUITE)),
    ?assertEqual(false, code:is_loaded(trace_sessions)),
    verify_specs(Modules),
    compare_with_ct(Default).

scan(Spec, Modules) ->
    #{suites := Suites, case_count := Count} = Report =
        emulator_inventory:inventory(Spec, Modules),
    ?assertEqual([], [S || #{status := unresolved} = S <- Suites]),
    ?assertEqual(0, maps:get(unresolved, Report)),
    Ids = [Id || #{cases := Cs} <- Suites, #{id := Id} <- Cs],
    ?assertEqual(Count, length(Ids)),
    ?assertEqual(Count, length(lists:usort(Ids))),
    Decoded = json:decode(iolist_to_binary(json:encode(Report))),
    ?assertEqual(Count, maps:get(<<"case_count">>, Decoded)),
    Report.

cases(Mod, #{suites := Suites}) ->
    [Cases] = [Cs || #{suite := M,cases := Cs} <- Suites, M =:= Mod],
    Cases.

paths(Cs) ->
    [{Name,Path} || #{id := [_,Path,Name,_]} <- Cs].

verify_specs(Modules) ->
    GH = scan("emulator_gh.spec", Modules),
    ?assertEqual(15, maps:get(skipped_cases, GH)),
    ?assertEqual([t_dynamic_resource_call],
                 [N || #{testcase := N,skip_reasons := [_]} <- cases(nif_SUITE, GH)]),
    Smoke = scan("emulator_smoke.spec", Modules),
    ?assertEqual(3, maps:get(skipped_cases, Smoke)),
    ?assertEqual([{fpe,[]},{cmp_integer,[]}], paths(cases(float_SUITE, Smoke))),
    Bench = scan("emulator_bench.spec", Modules),
    ?assertEqual(0, maps:get(skipped_cases, Bench)),
    ?assertMatch([#{groups := [#{properties := [#{repeat := 50}]}]}],
                 cases(estone_SUITE, Bench)),
    ?assertMatch([#{groups := [#{properties := [#{repeat := 10}]}]}],
                 cases(map_SUITE, Bench)),
    ?assertEqual(14, maps:get(suite_count, scan("emulator_trace.spec", Modules))),
    ?assertEqual(1, maps:get(suite_count, scan("emulator_node_container_SUITE.spec", Modules))).

%% Only the tests compile and load suites. Compare discovery with compiled
%% callbacks and Common Test on dynamic, parallel, mixed and ordinary lists.
compare_with_ct(Report) ->
    load(trace_sessions),
    lists:foreach(fun(M) ->
        load(M),
        Defs = ct_groups:find_groups(M, all, all, M:groups()),
        Expanded = ct_groups:expand_groups(M:all(), Defs, M),
        Expected = ct_paths(ct_groups:delete_subs(Expanded, Expanded), []),
        ?assertEqual(Expected, paths(cases(M, Report)))
    end, [port_trace_SUITE,match_spec_SUITE,dirty_nif_SUITE,nif_SUITE,
          receive_SUITE,beam_SUITE]).

load(M) ->
    File = atom_to_list(M) ++ ".erl",
    {ok,M,Bin} = compile:file(File, [binary,report_errors]),
    {module,M} = code:load_binary(M, File, Bin).

ct_paths([H|T], Path) -> ct_paths(H, Path) ++ ct_paths(T, Path);
ct_paths([], _) -> [];
ct_paths({conf,Props,_,Children,_}, Path) ->
    ct_paths(Children, Path ++ [proplists:get_value(name, Props)]);
ct_paths({_,Name}, Path) -> [{Name,Path}];
ct_paths(Name, Path) when is_atom(Name) -> [{Name,Path}].

fixture(All, Groups) ->
    fixture(All, Groups, []).

fixture(All, Groups, Skip) ->
    Forms = [form(S) || S <- ["-export([all/0,groups/0,x/1,y/1,init_per_suite/1]).",
                               "all() -> " ++ All ++ ".",
                               "groups() -> " ++ Groups ++ ".",
                               "x(_) -> error(do_not_run).",
                               "y(_) -> error(do_not_run).",
                               "init_per_suite(_) -> error(do_not_run)."]],
    emulator_inventory:describe(#{suite => example_SUITE}, all, Skip, Forms).

form(S) ->
    {ok,Tokens,_} = erl_scan:string(S),
    {ok,Form} = erl_parse:parse_form(Tokens),
    Form.

duplicate_paths_test() ->
    #{cases := [X,Y,Z],callbacks := Callbacks} = fixture("[x,y,x]", "[]"),
    ?assertEqual([<<"init_per_suite">>], Callbacks),
    ?assertMatch(#{id := [example_SUITE,[],x,1],order := 1}, X),
    ?assertMatch(#{id := [example_SUITE,[],y,1],order := 2}, Y),
    ?assertMatch(#{id := [example_SUITE,[],x,2],order := 3}, Z),
    #{cases := [_,Again]} = fixture("[x,x]", "[]"),
    ?assertEqual(maps:get(id,Z), maps:get(id,Again)).

nested_groups_test() ->
    #{cases := [First,Second,Third]} =
        fixture("[{group,a},{group,b,[parallel]}]",
                "[{a,[sequence],[x,{group,b}]},{b,[{repeat,3}],[x]}]"),
    ?assertMatch(#{groups := [#{mode := sequence}]}, First),
    ?assertMatch(#{id := [example_SUITE,[a,b],x,1],
                   groups := [_,#{mode := serial,properties := [#{repeat := 3}]}]}, Second),
    ?assertMatch(#{id := [example_SUITE,[b],x,1],
                   groups := [#{mode := parallel,properties := [parallel]}]}, Third).

inline_group_test() ->
    #{cases := Cs} = fixture("[{group,g}]", "[{g,[{sub,[],[x,y]},{sub2,[x]}]}]"),
    ?assertEqual([{x,[g,sub]},{y,[g,sub]},{x,[g,sub2]}], paths(Cs)).

skip_scope_test() ->
    Rules = [#{suite => example_SUITE, reason => <<"suite">>},
             #{suite => example_SUITE, group => g, reason => <<"group">>},
             #{suite => unrelated_SUITE, reason => <<"unrelated">>},
             #{suite => example_SUITE, testcase => x, reason => <<"case">>}],
    #{cases := Cs} = fixture("[x,{group,g},y]", "[{g,[{sub,[x,y]}]}]", Rules),
    ?assertEqual([[<<"suite">>,<<"case">>],
                  [<<"suite">>,<<"group">>,<<"case">>],
                  [<<"suite">>,<<"group">>],
                  [<<"suite">>]],
                 [Reasons || #{skip_reasons := Reasons} <- Cs]).

missing_callbacks_test() ->
    ?assertError(missing_all, emulator_inventory:describe(#{suite => m}, all, [], [])),
    Forms = [form("-export([all/0,x/1])."),form("all() -> [x].")],
    ?assertError({unexported_case,x},
                 emulator_inventory:describe(#{suite => m}, all, [], Forms)).

empty_and_skipped_test() ->
    ?assertMatch(#{status := ok,cases := []}, fixture("[]", "[]")),
    ?assertMatch(#{status := skipped,cases := [],reason := <<"disabled">>},
                 fixture("{skip,disabled}", "[]")).

unresolved_suite_test() ->
    Report = emulator_inventory:inventory("emulator.spec", ["missing_SUITE","beam_SUITE"]),
    ?assertMatch(#{unresolved := 1,case_count := 12}, Report),
    ?assertMatch([_,#{suite := missing_SUITE,status := unresolved,cases := []}],
                 maps:get(suites, Report)).

%% Test the public process boundary too. Bad arguments must fail, whereas a
%% missing suite must still leave usable JSON for the rest of the selection.
cli_test_() ->
    {timeout,30,fun() ->
        {0,Complete} = cli(["emulator.spec","beam_SUITE"]),
        ?assertMatch(#{<<"case_count">> := 12, <<"unresolved">> := 0},
                     json:decode(Complete)),
        {1,Partial} = cli(["emulator.spec","beam_SUITE","missing_SUITE"]),
        ?assertMatch(#{<<"case_count">> := 12, <<"unresolved">> := 1},
                     json:decode(Partial)),
        {1,Diagnostic} = cli(["unknown.spec","beam_SUITE"]),
        ?assertNotEqual(nomatch, binary:match(Diagnostic, <<"unknown_spec">>))
    end}.

cli(Args) ->
    Port = open_port({spawn_executable,os:find_executable("escript")},
                     [binary,exit_status,stderr_to_stdout,
                      {args,["inventory/emulator_inventory.erl"|Args]}]),
    collect(Port, <<>>).

collect(Port, Acc) ->
    receive
        {Port,{data,Data}} -> collect(Port, <<Acc/binary,Data/binary>>);
        {Port,{exit_status,Status}} -> {Status,Acc}
    end.

invalid_input_test_() ->
    [?_assertError(duplicate_suite, emulator_inventory:inventory("emulator.spec", ["a","a"])),
     ?_assertError({unknown_spec,"bad.spec"}, emulator_inventory:inventory("bad.spec", [])),
     ?_assertError({missing_or_cyclic_group,a}, fixture("[{group,a}]", "[]")),
     ?_assertError({missing_or_cyclic_group,a},
                   fixture("[{group,a}]", "[{a,[{group,b}]},{b,[{group,a}]}]")),
     ?_assertError(duplicate_group, fixture("[]", "[{a,[x]},{a,[y]}]")),
     ?_assertError({conflicting_group_properties,g},
                   fixture("[{group,g}]", "[{g,[parallel,sequence],[x]}]")),
     ?_assertError({unexported_case,z}, fixture("[z]", "[]")),
     ?_assertError({unresolved_helper,{unknown,0}}, fixture("unknown()", "[]")),
     ?_assertError({unresolved_helper,{all,0}}, fixture("all()", "[]")),
     ?_assertError({unsupported_call,helper,1}, fixture("helper(x)", "[]")),
     ?_assertError({unsupported_group_property,{repeat,bad}},
                   fixture("[{group,g}]", "[{g,[{repeat,bad}],[x]}]")),
     ?_assertError({unsupported_call,{erlang,self},0}, fixture("[self()]", "[]")),
     ?_assertError({unsupported_test,{sequence,seq}}, fixture("[{sequence,seq}]", "[]"))].
