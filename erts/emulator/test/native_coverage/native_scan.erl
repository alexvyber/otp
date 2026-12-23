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
%% Read compiled abstract code without loading or running the test modules.
-module(native_scan).
-export([main/1]).

main([Dir]) ->
    Files = filelib:wildcard(filename:join(Dir, "*.beam")),
    Modules = maps:from_list([scan(F) || F <- Files]),
    ok = file:write_file(filename:join(Dir, "calls.json"), json:encode(Modules)).

scan(File) ->
    {ok,{M,[{abstract_code,{raw_abstract_v1,Forms}},{exports,Exports}]}} =
        beam_lib:chunks(File, [abstract_code,exports]),
    Imports = maps:from_list([{FA,Mod} || {attribute,_,import,{Mod,FAs}} <- Forms,
                                          FA <- FAs]),
    Defined = maps:from_keys([{F,A} || {function,_,F,A,_} <- Forms], M),
    Context = maps:merge(Imports, Defined),
    Functions = maps:from_list(
        [{key(F,A), clauses(F,Cs,Context)} || {function,_,F,A,Cs} <- Forms]),
    %% Match test_server_ctrl's ~tw rendering, including quoted atoms.
    Labels = maps:from_list([{F,unicode:characters_to_binary(io_lib:format("~tw",[F]))}
                             || {F,1} <- Exports]),
    {M, #{labels => Labels,
          exports => [key(F,A) || {F,A} <- Exports],
          on_load => [key(F,A) || {attribute,_,on_load,{F,A}} <- Forms],
          functions => Functions}}.

key(Name, Arity) ->
    iolist_to_binary([atom_to_binary(Name), "/", integer_to_binary(Arity)]).

%% Keep literal testcase callback clauses separate. A wildcard or guard
%% remains a possible match, so include all of its calls.
clauses(F, Cs, Context) ->
    [[selector(F, Args), lists:usort(walk({Guards,Body}, Context))]
     || {clause,_,Args,Guards,Body} <- Cs].

selector(F, [{atom,_,Case},_]) when F =:= init_per_testcase; F =:= end_per_testcase ->
    atom_to_binary(Case);
selector(_, _) -> null.

walk({call,_,{atom,_,F},Args}, C) ->
    A = length(Args),
    [edge(maps:get({F,A},C,erlang),F,Args) | walk(Args,C)];
walk({call,_,{remote,_,{atom,_,M},{atom,_,F}},Args}, C) ->
    [edge(M,F,Args) | walk(Args,C)];
walk({call,_,{remote,_,_,_},Args}, C) ->
    [[dynamic,<<"remote">>] | walk(Args,C)];
walk({'fun',_,{function,F,A}}, C) ->
    [[maps:get({F,A},C,erlang),key(F,A)]];
walk({'fun',_,{function,{atom,_,M},{atom,_,F},{integer,_,A}}}, _) ->
    [[M,key(F,A)]];
walk({'fun',_,{function,_,_,_}}, _) ->
    [[dynamic,<<"reference">>]];
walk(T, C) when is_tuple(T) -> walk(tuple_to_list(T),C);
walk(L, C) when is_list(L) -> lists:flatmap(fun(X) -> walk(X,C) end,L);
walk(_, _) -> [].

%% Resolve the local-node MFA forms only when the target and arity are literal.
%% Still visit the arguments themselves for nested calls and closures.
edge(erlang,F,[{atom,_,M},{atom,_,Name},List|Opts])
  when (Opts =:= [] andalso (F =:= spawn orelse F =:= spawn_link orelse
                             F =:= spawn_monitor orelse F =:= apply)) orelse
       (length(Opts) =:= 1 andalso F =:= spawn_opt) ->
    arity(List, M, Name, 0);
edge(M,F,Args) ->
    [M,key(F,length(Args))].

arity({cons,_,_,Tail}, M, F, N) -> arity(Tail, M, F, N+1);
arity({nil,_}, M, F, N) -> [M,key(F,N)];
arity(_, _, _, _) -> [dynamic,<<"arity">>].
