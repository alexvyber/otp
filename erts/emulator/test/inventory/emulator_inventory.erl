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
-export([inventory/2, describe/4]).
-endif.

main([Spec | Modules]) ->
    try inventory(Spec, Modules) of
        Report ->
            io:setopts([{encoding,unicode}]),
            io:put_chars([json:encode(Report), $\n]),
            case maps:get(unresolved, Report) of
                0 -> ok;
                _ -> halt(1)
            end
    catch
        Class:Reason ->
            io:format(standard_error, "Inventory failed: ~p:~tp~n", [Class,Reason]),
            halt(1)
    end.

%% The Makefile supplies both original and generated module names. Ignore
%% generated files on disk, which may be absent or from an earlier build.
inventory(Spec, Modules) ->
    Entries = maps:from_list([module(M) || M <- Modules]),
    case map_size(Entries) =:= length(Modules) of
        true -> ok;
        false -> error(duplicate_suite)
    end,
    {Run, Skip} = selection(Spec, Entries),
    Suites = [suite(Mod, maps:get(Mod, Entries), Tests, Skip) ||
                 {Mod,Tests} <- Run],
    Cases = [C || #{cases := Cs} <- Suites, C <- Cs],
    #{schema => 1, spec => list_to_binary(Spec), suites => Suites,
      suite_count => length(Suites), case_count => length(Cases),
      skipped_cases => length([C || #{skip_reasons := [_|_]} = C <- Cases]),
      unresolved => length([M || #{suite := M,status := unresolved} <- Suites]),
      skip_rules => Skip}.

module(Arg) ->
    case string:split(Arg, ":", all) of
        [Name] -> {list_to_atom(Name), {list_to_atom(Name), original}};
        [Name,Source,Kind] ->
            {list_to_atom(Name), {list_to_atom(Source), list_to_atom(Kind)}}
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
    {Run,Skip} = ct_testspec:prepare_tests(TS, node()),
    ["emulator_test"] = lists:usort([filename:basename(element(1,T)) || T <- Run ++ Skip]),
    Selected = case Run of
                   [{_,all,all}] ->
                       [{M,all} || M <- lists:sort(maps:keys(Entries))];
                   _ ->
                       lists:map(fun({_,M,Tests}) -> {M,Tests} end, Run)
               end,
    {Selected, [skip_rule(R) || R <- Skip]}.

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
    Groups = case lists:member({groups,0}, Exports) of
                 true -> declaration(groups, [], Defs);
                 false -> []
             end,
    All = case Tests of
              all -> declaration(all, [], Defs);
              _ -> [select(T) || T <- Tests]
          end,
    Meta = Info#{callbacks => Callbacks},
    case All of
        {skip,Reason} ->
            Meta#{status => skipped, reason => format(Reason), cases => []};
        _ when is_list(All) ->
            GroupMap = maps:from_list([group(G) || G <- Groups]),
            case map_size(GroupMap) =:= length(Groups) of
                true -> ok;
                false -> error(duplicate_group)
            end,
            Leaves = expand(All, GroupMap, []),
            Cases = number(Leaves, Mod, [FA || FA <- Exports, maps:is_key(FA, Defs)], Skip),
            Meta#{status => ok, cases => Cases}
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
    {ok,Forms} = epp:parse_file(atom_to_list(Mod) ++ ".erl", [], []),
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
