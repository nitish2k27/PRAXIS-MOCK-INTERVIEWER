"""LangGraph assembly for the per-round interview loop + the turn-processor wrapper.

`build_interview_graph` wires the nodes and conditional-edge gates into a `StateGraph` over the
single `GraphState`, compiled with a `MemorySaver` so state persists across turns keyed by
`thread_id = session_id`. `InterviewEngine` is the thin turn-processor the WS layer drives:
`start()` produces the opening question; `process_turn()` advances one candidate utterance. The
graph runs from START to a terminal node (which stages `pending_utterance`) and then ends — it
never blocks waiting on the mic.
"""

from __future__ import annotations

from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph

from praxis.orchestrator.llm import LLMAdapter, get_llm
from praxis.orchestrator.nodes import (
    InterviewNodes,
    entry_router,
    intent_router,
    route_after_eval,
)
from praxis.reports.synthesize import ReportSynthesizer, get_report_synthesizer
from praxis.retrieval.hybrid import HybridRetriever, get_retriever
from praxis.rounds.hr import HR_ROUND, RoundConfig
from praxis.schemas.state import GraphState
from praxis.scoring.scorer import ScorerAdapter, get_scorer


def build_interview_graph(
    *,
    llm: LLMAdapter,
    scorer: ScorerAdapter,
    retriever: HybridRetriever,
    synthesizer: ReportSynthesizer,
    round_config: RoundConfig = HR_ROUND,
    checkpointer: Any | None = None,
) -> Any:
    nodes = InterviewNodes(
        llm=llm,
        scorer=scorer,
        retriever=retriever,
        synthesizer=synthesizer,
        round_config=round_config,
    )
    graph = StateGraph(GraphState)
    graph.add_node("intent", nodes.intent)
    graph.add_node("clarify", nodes.clarify)
    graph.add_node("evaluate", nodes.evaluate)
    graph.add_node("plan", nodes.plan)
    graph.add_node("probe", nodes.probe)
    graph.add_node("report", nodes.report)

    graph.add_conditional_edges(START, entry_router, {"plan": "plan", "intent": "intent"})
    graph.add_conditional_edges(
        "intent",
        intent_router,
        {"clarify": "clarify", "report": "report", "evaluate": "evaluate"},
    )
    graph.add_conditional_edges(
        "evaluate", route_after_eval, {"probe": "probe", "plan": "plan", "report": "report"}
    )
    for terminal in ("plan", "probe", "clarify", "report"):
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
        """Seed state and produce the opening question."""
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
