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
%% Inventory the emulator test sources without loading test modules.
-module(emulator_inventory).
-mode(compile).
-export([main/1]).

-ifdef(TEST).
-export([inventory/2, describe/4, run/2, encode/1]).
-endif.

main(Args) ->
    run(Args, fun erlang:halt/1).

run([Spec | Modules], Halt) ->
    try inventory(Spec, Modules) of
        Report ->
            io:setopts([{encoding,unicode}]),
            io:put_chars([encode(Report), $\n]),
            case maps:get(unresolved, Report) of
                0 -> ok;
                _ -> Halt(1)
            end
    catch
        Class:Reason ->
            io:format(standard_error, "Inventory failed: ~p:~tp~n", [Class,Reason]),
            Halt(1)
    end.

%% All atoms in the schema are names, even a testcase called true or null.
encode(Report) ->
    json:encode(Report, fun(A, _) when is_atom(A) -> json:encode_binary(atom_to_binary(A));
                           (V, Enc) -> json:encode_value(V, Enc)
                        end).

%% The Makefile supplies both original and generated module names. Ignore
%% generated files on disk, which may be absent or from an earlier build.
inventory(_, []) ->
    error(empty_manifest);
inventory(Spec, Modules) ->
    Entries = maps:from_list([module(M) || M <- Modules]),
    case map_size(Entries) =:= length(Modules) of
        true -> ok;
        false -> error(duplicate_suite)
    end,
    case Spec of
        "all" -> combined(Entries);
        _ -> report(Spec, Entries)
    end.

report(Spec, Entries) ->
    {Run, Skip} = selection(Spec, Entries),
    Suites = [suite(Mod, maps:get(Mod, Entries), Tests, Skip) ||
                 {Mod,Tests} <- Run],
    Cases = [C || #{cases := Cs} <- Suites, C <- Cs],
    Unmatched = [R || R <- Skip, not matched(R, Suites)],
    #{schema => 1, spec => list_to_binary(Spec), suites => Suites,
      suite_count => length(Suites), case_count => length(Cases),
      skipped_cases => length([C || #{skip_reasons := [_|_]} = C <- Cases]),
      unresolved => length([M || #{suite := M,status := unresolved} <- Suites])
                    + length(Unmatched),
      unmatched_skip_rules => Unmatched,
      skip_rules => Skip}.

matched(#{suite := Mod} = Rule, Suites) ->
    lists:any(fun(#{id := [_,Path,Name,_]}) -> matches(Rule, Path, Name) end,
              [C || #{suite := M,cases := Cs} <- Suites, M =:= Mod, C <- Cs]).

%% Keep the plans separate. A case can be skipped in one spec, explicitly
%% selected in another, or selected without its usual enclosing group.
combined(Entries) ->
    Specs = filelib:wildcard("emulator*.spec"),
    case lists:member("emulator.spec", Specs) of
        true -> ok;
        false -> error(missing_default_spec)
    end,
    Reports = [report(S, Entries) || S <- Specs],
    Pairs = [{Id,S} || #{spec := S,suites := Suites} <- Reports,
                       #{cases := Cs} <- Suites, #{id := Id} <- Cs],
    Index = maps:groups_from_list(fun({Id,_}) -> Id end, fun({_,S}) -> S end, Pairs),
    Ids = lists:sort(maps:keys(Index)),
    Unresolved = lists:sum([N || #{unresolved := N} <- Reports]),
    Result = #{schema => 1, spec => <<"all">>, reports => Reports,
               case_count => length(Ids), unresolved => Unresolved,
               case_index => [#{id => I,specs => maps:get(I, Index)}
                              || I <- Ids]},
    case Unresolved of
        0 ->
            Result#{unselected => [audit(M, maps:get(M, Entries), Ids)
                                   || M <- lists:sort(maps:keys(Entries))]};
        _ -> Result
    end.

%% A declared group may only occur nested inside another group. Count it
%% as reached there. Other exported functions can include ordinary helpers.
audit(Mod, {Source,_}, Ids) ->
    Forms = read_module(Source),
    Exports = lists:append([Es || {attribute,_,export,Es} <- Forms]),
    Groups = groups(Exports, functions(Forms)),
    Paths = [{Path,N} || [M,Path,N,_] <- Ids, M =:= Mod],
    Reached = lists:usort(lists:append([P || {P,_} <- Paths])),
    Unused = lists:sort(maps:keys(Groups)) -- Reached,
    Leaves = expand([{group,G} || G <- Unused], Groups, []),
    Cases = number(Leaves, Mod, Exports, []),
    Known = lists:usort([N || {_,N} <- Paths] ++ [N || {N,_} <- Leaves]),
    Other = lists:usort([N || {N,1} <- Exports -- callbacks()]) -- Known,
    #{suite => Mod, group_cases => [Id || #{id := Id} <- Cases],
      other_exports => Other}.

module(Arg) ->
    case string:split(Arg, ":", all) of
        [Name] -> {list_to_atom(Name), {list_to_atom(Name), original}};
        [Name,Source,Kind] when Kind =:= "no_opt"; Kind =:= "stripped_types" ->
            Base = filename:basename(Source, "_SUITE"),
            case Name =:= Base ++ "_" ++ Kind ++ "_SUITE" andalso Base =/= Source of
                true -> {list_to_atom(Name), {list_to_atom(Source), list_to_atom(Kind)}};
                false -> error({invalid_variant,Arg})
            end;
        _ -> error({invalid_module,Arg})
    end.

%% Use CT's testspec parser to resolve defines and normalize suite, group
%% and case selections. Only support the local emulator test directory.
selection(Spec, Entries) ->
    case lists:member(Spec, filelib:wildcard("emulator*.spec")) of
        true -> ok;
        false -> error({unknown_spec,Spec})
    end,
    TS = case ct_testspec:collect_tests_from_file([Spec], false) of
             [{_,TestSpec}] -> TestSpec;
             Other -> error({invalid_spec,Other})
         end,
    Node = node(),
    [{Node,Run,Skip}] = ct_testspec:prepare_tests(TS),
    {ok,Cwd} = file:get_cwd(),
    Dir = filename:join(filename:dirname(Cwd), "emulator_test"),
    case lists:usort([element(1,T) || T <- Run ++ Skip]) of
        [Dir] -> ok;
        Dirs -> error({unexpected_directories,Dirs})
    end,
    Selected = case Run of
                   [{_,all,all}] ->
                       check_sources(Entries),
                       [{M,all} || M <- lists:sort(maps:keys(Entries))];
                   _ ->
                       lists:map(fun({_,M,Tests}) -> {M,Tests} end, Run)
               end,
    case length(Selected) =:= length(lists:ukeysort(1, Selected)) of
        true -> ok;
        false -> error(duplicate_selection)
    end,
    {Selected, [skip_rule(R) || R <- Skip]}.

check_sources(Entries) ->
    Missing = [F || F <- filelib:wildcard("*_SUITE.erl"),
                    not maps:is_key(list_to_atom(filename:rootname(F)), Entries)],
    case Missing of
        [] -> ok;
        _ -> error({unlisted_suites,Missing})
    end.

skip_rule({_,Mod,Reason}) ->
    #{suite => Mod, reason => unicode:characters_to_binary(Reason)};
skip_rule({Dir,Mod,{Group,all},Reason}) when is_atom(Group) ->
    (skip_rule({Dir,Mod,Reason}))#{group => Group};
skip_rule({Dir,Mod,Name,Reason}) when is_atom(Name) ->
    (skip_rule({Dir,Mod,Reason}))#{testcase => Name}.

suite(Mod, {Source,Kind}, Tests, Skip) ->
    File = atom_to_list(Source) ++ ".erl",
    Info = #{suite => Mod, source => list_to_binary(File), variant => Kind},
    try
        describe(Info, Tests, Skip, read_module(Source))
    catch
        Class:Error ->
            Info#{status => unresolved, reason => format({Class,Error}), cases => []}
    end.

describe(#{suite := Mod} = Info, Tests, Skip, Forms) ->
    Exports = lists:append([Es || {attribute,_,export,Es} <- Forms]),
    Defs = functions(Forms),
    case lists:member({all,0}, Exports) andalso maps:is_key({all,0}, Defs) of
        true -> ok;
        false -> error(missing_all)
    end,
    Callbacks = [atom_to_binary(F) || {F,A} <- callbacks(),
                                      lists:member({F,A}, Exports)],
    All = case Tests of
              all -> declaration(all, [], Defs);
              _ -> [select(T) || T <- Tests]
          end,
    Meta = Info#{callbacks => Callbacks},
    case All of
        {skip,Reason} ->
            Meta#{status => skipped, reason => format(Reason), cases => []};
        _ when is_list(All) ->
            Leaves = expand(All, groups(Exports, Defs), []),
            Cases = number(Leaves, Mod, [FA || FA <- Exports, maps:is_key(FA, Defs)], Skip),
            Meta#{status => ok, cases => Cases}
    end.

groups(Exports, Defs) ->
    Groups = case lists:member({groups,0}, Exports) of
                 true -> declaration(groups, [], Defs);
                 false -> []
             end,
    Map = maps:from_list([group(G) || G <- Groups]),
    case map_size(Map) =:= length(Groups) of
        true -> Map;
        false -> error(duplicate_group)
    end.

callbacks() ->
    [{init_per_suite,1}, {end_per_suite,1}, {init_per_group,2}, {end_per_group,2},
     {init_per_testcase,2}, {end_per_testcase,2}].

select({Group,all}) when is_atom(Group) -> {group,Group};
select(Case) when is_atom(Case) -> Case.

format(Term) ->
    unicode:characters_to_binary(io_lib:format("~0tp", [Term])).

%% Parse through epp to honor includes, conditional compilation and macros.
%% Keep only the declarations. No compiler transforms or on_load callbacks.
read_module(Mod) ->
    Forms = case epp:parse_file(atom_to_list(Mod) ++ ".erl", [], []) of
                {ok,Fs} -> Fs;
                {error,Reason} -> error({source_error,Mod,Reason})
            end,
    case [E || {error,E} <- Forms] of
        [] -> ok;
        Errors -> error({parse_errors,Errors})
    end,
    [Mod] = [M || {attribute,_,module,M} <- Forms],
    Forms.

functions(Forms) ->
    maps:from_list([{{F,A},Cs} || {function,_,F,A,Cs} <- Forms]).

%% Evaluate only discovery expressions, with explicit handlers for helper
%% calls. Removing a definition while visiting it detects recursive helpers.
%% The input is trusted OTP source, as for other test build targets.
declaration(F, Args, Defs) ->
    Key = {F,length(Args)},
    case maps:take(Key, Defs) of
        {[{clause,_,Params,[],Body}],Rest} ->
            Bs = lists:foldl(fun({{var,_,V},Arg}, B) -> erl_eval:add_binding(V,Arg,B) end,
                             erl_eval:new_bindings(), lists:zip(Params, Args)),
            Local = fun(Name,[]) -> declaration(Name, [], Rest);
                       (Name,As) -> error({unsupported_call,Name,length(As)})
                    end,
            {value,Value,_} = erl_eval:exprs(Body, Bs, {value,Local}, {value,fun external/2}),
            Value;
        _ ->
            error({unresolved_helper,Key})
    end.

external({erlang,'++'}, [L,R]) -> L ++ R;
external({os,type}, []) -> os:type();
external({maps,keys}, [Map]) -> maps:keys(Map);
external({trace_sessions,F}, Args) when F =:= all; F =:= groups ->
    declaration(F, Args, functions(read_module(trace_sessions)));
external(Target, Args) -> error({unsupported_call,Target,length(Args)}).

group({Name,Children}) -> group({Name,[],Children});
group({Name,Props,Children}) when is_atom(Name), is_list(Props), is_list(Children) ->
    {Name,{Props,Children}}.

expand(Items, Defs, Path) ->
    lists:flatmap(fun(Item) -> expand_item(Item, Defs, Path) end, Items).

expand_item({group,Name}, Defs, Path) ->
    expand_item({group,Name,default}, Defs, Path);
expand_item({group,Name,Override}, Defs, Path) ->
    case maps:take(Name, Defs) of
        {{Props,Children},Rest} ->
            Actual = case Override of default -> Props; _ -> Override end,
            descend(Name, Actual, Children, Rest, Path);
        error ->
            error({missing_or_cyclic_group,Name})
    end;
expand_item({Name,Props,Children}, Defs, Path) when is_list(Props), is_list(Children) ->
    descend(Name, Props, Children, Defs, Path);
expand_item({Name,Children}, Defs, Path) when is_atom(Name), is_list(Children) ->
    descend(Name, [], Children, Defs, Path);
expand_item(Name, _, Path) when is_atom(Name) ->
    [{Name,lists:reverse(Path)}];
expand_item(Item, _, _) -> error({unsupported_test,Item}).

descend(Name, Props, Children, Defs, Path) when is_atom(Name), is_list(Props) ->
    Mode = case {lists:member(parallel, Props),lists:member(sequence, Props)} of
               {false,false} -> serial;
               {true,false} -> parallel;
               {false,true} -> sequence;
               {true,true} -> error({conflicting_group_properties,Name})
           end,
    Group = #{name => Name, mode => Mode, properties => [property(P) || P <- Props]},
    expand(Children, Defs, [Group|Path]).

property(P) when is_atom(P) -> P;
property({P,N}) when is_atom(P), is_integer(N) -> #{P => N};
property(P) -> error({unsupported_group_property,P}).

%% Case order is local to the selected suite. Occurrence counts are scoped
%% to a path so that inserting a different test does not change existing IDs.
number(Leaves, Mod, Exports, Skip) ->
    {Cases,_} = lists:mapfoldl(
        fun({Order,{Name,Groups}}, Seen) ->
            case lists:member({Name,1}, Exports) of
                true -> ok;
                false -> error({unexported_case,Name})
            end,
            Path = [G || #{name := G} <- Groups],
            Key = {Path,Name},
            N = maps:get(Key, Seen, 0) + 1,
            Reasons = [Reason || #{suite := S,reason := Reason} = Rule <- Skip,
                                 S =:= Mod, matches(Rule, Path, Name)],
            Row = #{id => [Mod,Path,Name,N], testcase => Name, groups => Groups,
                    order => Order, occurrence => N, skip_reasons => Reasons},
            {Row,Seen#{Key => N}}
        end, #{}, lists:enumerate(Leaves)),
    Cases.

matches(#{group := Group}, Path, _) -> lists:member(Group, Path);
matches(#{testcase := Case}, _, Name) -> Name =:= Case;
matches(#{}, _, _) -> true.
