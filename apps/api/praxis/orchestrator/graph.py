"""LangGraph assembly for the multi-round interview controller + the turn-processor wrapper.

`build_interview_graph` wires the round-agnostic per-round nodes and the controller nodes into a
single `StateGraph` over the one `GraphState`, compiled with a `MemorySaver` so state persists
across turns keyed by `thread_id = session_id`. All round sequencing / gating / early-exit is
conditional edges (`entry_router`, `intent_router`, `route_after_eval`, `route_after_round`) — no
imperative control flow. `InterviewEngine` is the thin turn-processor the WS layer drives:
`start()` runs the controller setup + opening question; `process_turn()` advances one candidate
utterance (a round transition happens inside one invocation, staging the next round's opening).
The graph runs from START to a terminal node (which stages `pending_utterance`) and then ends —
it never blocks waiting on the mic.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from praxis.orchestrator.llm import LLMAdapter, get_llm
from praxis.orchestrator.nodes import (
    InterviewNodes,
    entry_router,
    intent_router,
    route_after_eval,
    route_after_round,
)
from praxis.reports.synthesize import ReportSynthesizer, get_report_synthesizer
from praxis.retrieval.hybrid import HybridRetriever, get_retriever
from praxis.rounds import ROUND_CONFIGS, RoundConfig
from praxis.schemas.state import GraphState
from praxis.scoring.scorer import ScorerAdapter, get_scorer


def build_interview_graph(
    *,
    llm: LLMAdapter,
    scorer: ScorerAdapter,
    retriever: HybridRetriever,
    synthesizer: ReportSynthesizer,
    rounds: Mapping[str, RoundConfig] = ROUND_CONFIGS,
    checkpointer: Any | None = None,
) -> Any:
    nodes = InterviewNodes(
        llm=llm,
        scorer=scorer,
        retriever=retriever,
        synthesizer=synthesizer,
        rounds=rounds,
    )
    graph = StateGraph(GraphState)
    graph.add_node("controller_setup", nodes.controller_setup)
    graph.add_node("intent", nodes.intent)
    graph.add_node("clarify", nodes.clarify)
    graph.add_node("evaluate", nodes.evaluate)
    graph.add_node("plan", nodes.plan)
    graph.add_node("probe", nodes.probe)
    graph.add_node("round_summary", nodes.round_summary)
    graph.add_node("advance_round", nodes.advance_round)
    graph.add_node("final_report", nodes.final_report)

    graph.add_conditional_edges(
        START, entry_router, {"controller_setup": "controller_setup", "intent": "intent"}
    )
    graph.add_edge("controller_setup", "plan")
    graph.add_conditional_edges(
        "intent",
        intent_router,
        {"clarify": "clarify", "round_summary": "round_summary", "evaluate": "evaluate"},
    )
    graph.add_conditional_edges(
        "evaluate",
        route_after_eval,
        {"probe": "probe", "plan": "plan", "round_summary": "round_summary"},
    )
    graph.add_conditional_edges(
        "round_summary",
        route_after_round,
        {"advance_round": "advance_round", "final_report": "final_report"},
    )
    graph.add_edge("advance_round", "plan")
    for terminal in ("plan", "probe", "clarify", "final_report"):
        graph.add_edge(terminal, END)

    return graph.compile(checkpointer=checkpointer or MemorySaver())


class InterviewEngine:
    """Turn-processor over the compiled graph. State lives in the checkpointer per session."""

    def __init__(self, graph: Any) -> None:
        self._graph = graph

    @staticmethod
    def _config(session_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": session_id}}

    async def start(self, initial_state: GraphState) -> GraphState:
        """Seed state, build the round plan, and produce the first round's opening question."""
        payload = initial_state.model_dump()
        payload["is_start"] = True
        result = await self._graph.ainvoke(payload, config=self._config(initial_state.session_id))
        return GraphState.model_validate(result)

    async def process_turn(self, session_id: str, transcript: str) -> GraphState:
        """Advance one candidate utterance; returns the updated state with `pending_utterance`."""
        result = await self._graph.ainvoke(
            {"is_start": False, "incoming_transcript": transcript},
            config=self._config(session_id),
        )
        return GraphState.model_validate(result)


def get_interview_engine() -> InterviewEngine:
    """Build an engine wired to the real adapters. The WS layer overrides for tests."""
    graph = build_interview_graph(
        llm=get_llm(),
        scorer=get_scorer(),
        retriever=get_retriever(),
        synthesizer=get_report_synthesizer(),
    )
    return InterviewEngine(graph)
