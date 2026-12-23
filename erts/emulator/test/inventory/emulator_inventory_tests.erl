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
%% Run in a separate VM. Keep synthetic suites and generated variants out
%% of the emulator test directory.
-module(emulator_inventory_tests).
-mode(compile).
-include_lib("eunit/include/eunit.hrl").
-export([main/1]).

main(Modules) ->
    File = "inventory/emulator_inventory.erl",
    {ok,_} = cover:start(),
    {ok,Mod} = cover:compile(File, [{d,'TEST'}]),
    Tests = {timeout,600,fun() -> real_suites(Modules) end},
    case eunit:test([?MODULE,Tests], [verbose]) of
        ok -> check_coverage(Mod);
        error -> halt(1)
    end.

check_coverage(Mod) ->
    {ok,{Mod,{Hit,Miss}}} = cover:analyse(Mod, coverage, module),
    {ok,Lines} = cover:analyse(Mod, coverage, line),
    {ok,Functions} = cover:analyse(Mod, calls, function),
    {ok,Clauses} = cover:analyse(Mod, calls, clause),
    Missing = [L || {{_,L},{0,1}} <- Lines],
    Uncalled = [FA || {FA,0} <- Functions ++ Clauses],
    io:format("~p: ~p/~p executable lines, ~p functions, ~p clauses~n",
              [Mod,Hit,Hit+Miss,length(Functions),length(Clauses)]),
    case {Hit > 0,Miss,Uncalled} of
        {true,0,[]} -> ok;
        _ ->
            io:format(standard_error, "Missed lines ~w, uncalled functions or clauses ~w~n",
                      [Missing,Uncalled]),
            halt(1)
    end.

%% Keep this independent of how the inventory expands groups.
real_suites(Modules) ->
    All = emulator_inventory:inventory("all", Modules),
    #{reports := Reports,unresolved := 0} = All,
    ?assertEqual(filelib:wildcard("emulator*.spec"),
                 [binary_to_list(S) || #{spec := S} <- Reports]),
    lists:foreach(fun check_report/1, Reports),
    Default = plan("emulator.spec", Reports),
    ?assertEqual(Default, emulator_inventory:inventory("emulator.spec", lists:reverse(Modules))),
    #{suites := Suites} = Default,
    Originals = [S || #{variant := original} = S <- Suites],
    Variants = [S || #{variant := Kind} = S <- Suites, Kind =/= original],
    Files = lists:sort([binary_to_list(F) || #{source := F} <- Originals]),
    %% A previously built tree can contain generated .erl files too.
    Generated = [atom_to_list(M) ++ ".erl" || #{suite := M} <- Variants],
    ?assertEqual(Files, lists:sort(filelib:wildcard("*_SUITE.erl") -- Generated)),
    ?assertEqual(105, length(Originals)),
    Stripped = [bs_bincomp,bs_construct,bs_match_bin,bs_match_int,
                bs_match_tail,bs_match_misc,bs_utf],
    NoOpt = [bs_bit_binaries,guard,map|Stripped],
    Expected = lists:sort([{atom_to_list(B) ++ "_" ++ atom_to_list(K) ++ "_SUITE",
                            atom_to_list(B) ++ "_SUITE.erl",K}
                           || {K,Bases} <- [{no_opt,NoOpt},{stripped_types,Stripped}],
                              B <- Bases]),
    ?assertEqual(Expected, lists:sort([{atom_to_list(M),binary_to_list(F),K}
                                      || #{suite := M,source := F,variant := K} <- Variants])),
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
    Signals = case os:type() of {win32,_} -> 0; _ -> 10 end,
    ?assertEqual(Signals, length(cases(os_signal_SUITE, Default))),
    ?assertEqual(2244 + Signals, maps:get(case_count, Default)),
    ?assertEqual(false, code:is_loaded(beam_SUITE)),
    ?assertEqual(false, code:is_loaded(trace_sessions)),
    verify_specs(Reports),
    verify_union(All, Default),
    compare_with_ct(All, Originals, Variants).

plan(Spec, Reports) ->
    [Plan] = [R || #{spec := S} = R <- Reports, binary_to_list(S) =:= Spec],
    Plan.

check_report(#{suites := Suites,case_count := Count} = Report) ->
    ?assertEqual([], [S || #{status := unresolved} = S <- Suites]),
    ?assertEqual(0, maps:get(unresolved, Report)),
    ?assertEqual([], maps:get(unmatched_skip_rules, Report)),
    ?assertEqual(length(Suites), maps:get(suite_count, Report)),
    Ids = ids(Report),
    ?assertEqual(Count, length(Ids)),
    ?assertEqual(Count, length(lists:usort(Ids))),
    Decoded = json:decode(iolist_to_binary(emulator_inventory:encode(Report))),
    ?assertEqual(Count, maps:get(<<"case_count">>, Decoded)).

ids(#{suites := Suites}) ->
    [maps:get(id, C) || S <- Suites, C <- maps:get(cases, S)].

verify_union(#{case_index := Index,reports := Reports,unselected := Audit,
               case_count := Count}, Default) ->
    Expected = lists:sort([{Id,maps:get(spec,R)} || R <- Reports, Id <- ids(R)]),
    ?assertEqual(Expected, lists:sort([{I,S} || #{id := I,specs := Ss} <- Index, S <- Ss])),
    ?assertEqual(length(lists:usort([I || {I,_} <- Expected])), Count),
    ?assertEqual(Count, length(Index)),
    ?assertEqual([[erts_debug_SUITE,[interpreter_size_bench],interpreter_size_bench,1],
                  [estone_SUITE,[estone_bench],estone_bench,1],
                  [float_SUITE,[],cmp_integer,1],
                  [map_SUITE,[benchmarks],benchmarks,1]],
                 [I || #{id := I} <- Index] -- ids(Default)),
    ?assertEqual([[map_no_opt_SUITE,[benchmarks],benchmarks,1] |
                  [[port_bif_SUITE,[command_e],N,1] ||
                      N <- [command_e_1,command_e_2,command_e_3,command_e_4]]],
                 lists:append([Cs || #{group_cases := Cs} <- Audit])),
    [Signal] = [Fs || #{suite := os_signal_SUITE,other_exports := Fs} <- Audit],
    ?assert(lists:member(t_sigcont, Signal)).

cases(Mod, #{suites := Suites}) ->
    [Cases] = [Cs || #{suite := M,cases := Cs} <- Suites, M =:= Mod],
    Cases.

paths(Cs) ->
    [{Name,Path} || #{id := [_,Path,Name,_]} <- Cs].

verify_specs(Reports) ->
    GH = plan("emulator_gh.spec", Reports),
    ?assertEqual(ids(plan("emulator.spec", Reports)), ids(GH)),
    ?assertEqual(15, maps:get(skipped_cases, GH)),
    ?assertEqual([t_dynamic_resource_call],
                 [N || #{testcase := N,skip_reasons := [_]} <- cases(nif_SUITE, GH)]),
    Smoke = plan("emulator_smoke.spec", Reports),
    ?assertEqual(25, maps:get(case_count, Smoke)),
    ?assertEqual(3, maps:get(skipped_cases, Smoke)),
    ?assertEqual([{fpe,[]},{cmp_integer,[]}], paths(cases(float_SUITE, Smoke))),
    Bench = plan("emulator_bench.spec", Reports),
    ?assertEqual(23, maps:get(case_count, Bench)),
    ?assertEqual(0, maps:get(skipped_cases, Bench)),
    ?assertMatch([#{groups := [#{properties := [#{repeat := 50}]}]}],
                 cases(estone_SUITE, Bench)),
    ?assertMatch([#{groups := [#{properties := [#{repeat := 10}]}]}],
                 cases(map_SUITE, Bench)),
    ?assertMatch(#{suite_count := 14,case_count := 438},
                 plan("emulator_trace.spec", Reports)),
    ?assertMatch(#{suite_count := 1,case_count := 20},
                 plan("emulator_node_container_SUITE.spec", Reports)).

%% Use the compiled callbacks and CT's own group expansion as an independent
%% check. Two suites require BIFs introduced in OTP 30.
compare_with_ct(#{reports := Reports,unselected := Audit}, Originals, Variants) ->
    load(trace_sessions, "trace_sessions.erl", []),
    Modules = [M || #{suite := M} <- Originals ++ Variants],
    Excluded = case list_to_integer(erlang:system_info(otp_release)) of
                   N when N >= 30 -> [];
                   _ -> [binary_SUITE,bitops_SUITE]
               end,
    io:format(user, "Checking compiled Common Test declarations for ~p suites. "
                    "Excluded on this OTP release: ~w~n",
              [length(Modules -- Excluded),Excluded]),
    with_directory(fun(Dir) ->
        lists:foreach(fun(#{suite := M} = S) ->
            case lists:member(M, Excluded) of
                true -> ok;
                false -> compile_suite(S, Dir)
            end
        end, Originals ++ Variants)
    end),
    lists:foreach(fun(M) -> check_exports(M, Reports, Audit) end, Modules -- Excluded),
    lists:foreach(fun(#{spec := Spec,suites := Suites} = Report) ->
        [{_,TS}] = ct_testspec:collect_tests_from_file([binary_to_list(Spec)], false),
        {Run,_} = ct_testspec:prepare_tests(TS, node()),
        Expected = case Run of
                       [{_,all,all}] -> [{M,all} || M <- Modules];
                       _ -> [{M,Ts} || {_,M,Ts} <- Run]
                   end,
        ?assertEqual(lists:sort([M || {M,_} <- Expected]),
                     lists:sort([M || #{suite := M} <- Suites])),
        lists:foreach(fun({M,Ts}) ->
            case lists:member(M, Excluded) of
                true -> ok;
                false -> compare_cases(M, Ts, cases(M, Report))
            end
        end, Expected)
    end, Reports).

ct_definitions(M) ->
    Groups = case erlang:function_exported(M, groups, 0) of
                 true -> M:groups();
                 false -> []
             end,
    ct_groups:find_groups(M, all, all, Groups).

%% Account for every compiled arity-one export, including helpers. A case
%% reached only through a nested group must not appear as a dormant group.
check_exports(M, Reports, Audit) ->
    Selected = [{N,P} || R <- Reports, [S,P,N,_] <- ids(R), S =:= M],
    Reached = lists:usort(lists:append([P || {_,P} <- Selected])),
    Unused = [{N,[Name || {Name,_} <- P]} ||
                 {N,[{G,_}|_] = P} <- ct_paths(ct_definitions(M), []),
                 not lists:member(G, Reached)],
    [#{group_cases := GroupIds,other_exports := Other}] =
        [A || #{suite := S} = A <- Audit, S =:= M],
    ?assertEqual({M,lists:sort(Unused)},
                 {M,lists:sort([{N,P} || [_,P,N,_] <- GroupIds])}),
    Names = [N || {N,1} <- M:module_info(exports)] --
        [module_info,init_per_suite,end_per_suite],
    Known = lists:usort([N || {N,_} <- Selected ++ Unused]),
    ?assertEqual({M,lists:sort(Names)}, {M,lists:sort(Known ++ Other)}).

compare_cases(M, Tests, Cases) ->
    Defs = ct_definitions(M),
    All = case Tests of
              all -> M:all();
              _ -> [case T of {G,all} -> {group,G}; _ -> T end || T <- Tests]
          end,
    Expanded = ct_groups:expand_groups(All, Defs, M),
    Expected = ct_paths(ct_groups:delete_subs(Expanded, Expanded), []),
    Actual = [{N,[{G,[ct_property(P) || P <- Ps]} || #{name := G,properties := Ps} <- Gs]}
              || #{testcase := N,groups := Gs} <- Cases],
    ?assertEqual({M,Expected}, {M,Actual}),
    lists:foreach(fun(#{id := [Suite,P,N,I],testcase := Test,groups := Gs,occurrence := J}) ->
        ?assertEqual({M,[G || #{name := G} <- Gs],Test,J}, {Suite,P,N,I})
    end, Cases),
    ?assert(lists:all(fun({N,_}) -> erlang:function_exported(M, N, 1) end, Expected)),
    ?assertEqual(lists:seq(1,length(Expected)), [I || #{order := I} <- Cases]).

ct_property(P) when is_atom(P) -> P;
ct_property(P) ->
    [Pair] = maps:to_list(P),
    Pair.

compile_suite(#{variant := original,suite := M,source := Src}, _) ->
    load(M, binary_to_list(Src), []);
compile_suite(#{variant := Kind,suite := M,source := Src}, Dir) ->
    %% Match the Makefile's module rename before preprocessing ?MODULE.
    {ok,Source} = file:read_file(Src),
    Name = atom_to_binary(M),
    Old = filename:rootname(Src),
    New = binary:replace(Source, <<"-module(",Old/binary,").">>,
                         <<"-module(",Name/binary,").">>),
    ?assertNotEqual(Source, New),
    Options = case Kind of
                  no_opt -> [no_copt,no_postopt,no_ssa_opt,no_bsm_opt];
                  stripped_types -> [strip_types]
              end,
    File = filename:join(Dir, atom_to_list(M) ++ ".erl"),
    ok = file:write_file(File, New, [exclusive]),
    try load(M, File, [{i,"."}|Options])
    after ok = file:delete(File)
    end.

load(M, File, Options) ->
    {ok,M,Bin} = compile:file(File, [binary,report_errors|Options]),
    {module,M} = code:load_binary(M, File, Bin).

with_directory(Test) ->
    Temp = os:getenv("TMPDIR", os:getenv("TEMP", "/tmp")),
    Dir = filename:absname(filename:join(Temp, "inventory-" ++ os:getpid() ++ "-" ++
                                              integer_to_list(erlang:unique_integer([positive])))),
    ok = file:make_dir(Dir),
    try Test(Dir)
    after ok = file:del_dir(Dir)
    end.

ct_paths([H|T], Path) -> ct_paths(H, Path) ++ ct_paths(T, Path);
ct_paths([], _) -> [];
ct_paths({conf,Props,_,Children,_}, Path) ->
    Group = proplists:get_value(name, Props),
    Properties = proplists:delete(suite, proplists:delete(name, Props)),
    ct_paths(Children, Path ++ [{Group,Properties}]);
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

%% A private directory exercises the real testspec parser and epp. No
%% source tree files need to be renamed or changed to simulate failures.
workspace(Spec, Test) ->
    with_directory(fun(Dir) ->
        {ok,Old} = file:get_cwd(),
        ok = file:set_cwd(Dir),
        Files = [{"emulator.spec",Spec},
                 {"bad_SUITE.erl","-module(bad_SUITE).\n-error(invalid).\n"},
                 {"good_SUITE.erl","-module(good_SUITE).\n"
                                   "-export([all/0,x/1]).\n"
                                   "all() -> [x].\nx(_) -> error(do_not_run).\n"}],
        try
            [ok = file:write_file(F, B, [exclusive]) || {F,B} <- Files],
            Test()
        after
            [file:delete(F) || {F,_} <- Files],
            ok = file:set_cwd(Old)
        end
    end).

-define(ALL_SUITES, "{suites,\"../emulator_test\",all}.\n").

unresolved_suite_test() ->
    workspace(?ALL_SUITES, fun() ->
        Mods = ["missing_SUITE","bad_SUITE","good_SUITE"],
        Report = emulator_inventory:inventory("emulator.spec", Mods),
        ?assertMatch(#{unresolved := 2,case_count := 1}, Report),
        [#{suite := bad_SUITE,status := unresolved,reason := Bad,cases := []},
         #{suite := good_SUITE,status := ok},
         #{suite := missing_SUITE,status := unresolved,reason := Missing,cases := []}]
            = maps:get(suites, Report),
        ?assertNotEqual(nomatch, binary:match(Bad, <<"parse_errors">>)),
        ?assertNotEqual(nomatch, binary:match(Missing, <<"source_error">>)),
        ?assertMatch(#{unresolved := 2}, emulator_inventory:inventory("all", Mods)),
        ?assertError({unlisted_suites,["bad_SUITE.erl"]},
                     emulator_inventory:inventory("emulator.spec", ["good_SUITE"]))
    end).

invalid_spec_test() ->
    workspace("{invalid.", fun() ->
        ?assertError({invalid_spec,_},
                     emulator_inventory:inventory("emulator.spec", ["good_SUITE"]))
    end).

missing_default_spec_test() ->
    with_directory(fun(Dir) ->
        {ok,Old} = file:get_cwd(),
        ok = file:set_cwd(Dir),
        try
            ?assertError(missing_default_spec, emulator_inventory:inventory("all", ["a"]))
        after ok = file:set_cwd(Old)
        end
    end).

json_names_test() ->
    Names = [true,false,null,'héllo'],
    Encoded = emulator_inventory:encode(#{id => [example_SUITE,Names,null,1]}),
    Expected = [atom_to_binary(N) || N <- Names],
    ?assertEqual(#{<<"id">> => [<<"example_SUITE">>,Expected,<<"null">>,1]},
                 json:decode(iolist_to_binary(Encoded))).

wrong_directory_test() ->
    workspace("{suites,\"other/emulator_test\",good_SUITE}.", fun() ->
        ?assertError({unexpected_directories,_},
                     emulator_inventory:inventory("emulator.spec", ["good_SUITE"]))
    end).

duplicate_selection_test() ->
    Spec = "{merge_tests,false}.\n{suites,\"../emulator_test\",good_SUITE}.\n"
           "{suites,\"../emulator_test\",good_SUITE}.\n",
    workspace(Spec, fun() ->
        ?assertError(duplicate_selection,
                     emulator_inventory:inventory("emulator.spec", ["good_SUITE"]))
    end).

stale_skip_test() ->
    Spec = "{suites,\"../emulator_test\",good_SUITE}.\n"
           "{skip_cases,\"../emulator_test\",good_SUITE,[gone],\"old\"}.\n",
    workspace(Spec, fun() ->
        ?assertMatch(#{unresolved := 1,skipped_cases := 0,
                       unmatched_skip_rules := [#{testcase := gone}]},
                     emulator_inventory:inventory("emulator.spec", ["good_SUITE"]))
    end).

entry_point_test() ->
    Args = ["emulator_node_container_SUITE.spec","node_container_SUITE"],
    ?assertEqual(ok, emulator_inventory:main(Args)),
    Halt = fun(Code) -> {exit,Code} end,
    ?assertEqual({exit,1}, emulator_inventory:run(["unknown.spec","a"], Halt)),
    workspace(?ALL_SUITES, fun() ->
        ?assertEqual({exit,1}, emulator_inventory:run(["emulator.spec","bad_SUITE",
                                                      "good_SUITE"], Halt))
    end).

%% Test the public process boundary too. Bad arguments must fail, whereas a
%% missing suite must still leave usable JSON for the rest of the selection.
cli_test_() ->
    {timeout,30,fun() ->
        {0,Complete} = cli(["emulator_node_container_SUITE.spec","node_container_SUITE"]),
        ?assertMatch(#{<<"case_count">> := 20, <<"unresolved">> := 0},
                     json:decode(Complete)),
        Sources = [filename:rootname(F) || F <- filelib:wildcard("*_SUITE.erl")],
        {1,Partial} = cli(["emulator.spec","missing_SUITE"|Sources]),
        ?assertMatch(#{<<"case_count">> := Count, <<"unresolved">> := 1} when Count > 0,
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
     ?_assertError({invalid_variant,_}, emulator_inventory:inventory("emulator.spec",
                                  ["a_no_opt_SUITE:b_SUITE:no_opt"])),
     ?_assertError({invalid_module,_}, emulator_inventory:inventory("emulator.spec",
                                  ["a_unknown_SUITE:a_SUITE:unknown"])),
     ?_assertError(empty_manifest, emulator_inventory:inventory("emulator.spec", [])),
     ?_assertError({unknown_spec,"bad.spec"}, emulator_inventory:inventory("bad.spec", ["a"])),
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
