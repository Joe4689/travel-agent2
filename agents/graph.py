import operator
from collections.abc import Callable
from dataclasses import asdict
from datetime import date
from typing import Annotated, TypedDict

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from agents.decide import Decision, decide
from agents.extract import StructuredLLM, extract
from agents.form_note import form_note
from agents.grounding import FAMILY_WORDS, Message, bare_amount, stated_child_ages, tidy_extraction
from agents.merge import MergeResult, Notes, answers_open_question, merge, only_gives_ages
from agents.reply import FALLBACK, build_reply, confirmed_lead
from agents.side_answer import answer_side_question
from schemas.trip import Extraction, TripSpec


ACCOMMODATION = "accommodation_budget_amount"
# the summary mentioned the hotel budget: "800" alone answers that, "make it 800" doesn't
BARE_ACCOMMODATION = "bare_accommodation_budget_amount"


class ChatState(TypedDict, total=False):
    messages: Annotated[list[dict], operator.add]
    # the logged-in account, never an ID from the request body
    user_id: str
    # services/memory.py TravelPreferences as loaded when the chat began; no node reads them yet
    preferences: dict
    spec: dict
    awaiting_confirmation: bool
    confirmed: bool
    ask_counts: dict[str, int]
    reply: str
    # the field our last question was about, when a bare "800" could mean two things
    pending: str | None
    # what the traveller really saw, when the chat service replaced the reply
    shown_reply: str | None
    # the fields that our last message asked for or mentioned as missing
    asked: list[str]
    # children were mentioned at some point, so "one room" isn't enough to fill the rooms
    children: bool
    # agents/merge.py Notes: details that the form has no place for yet
    notes: dict
    # for a confirmed trip: what to say before the hotels, and whether it was confirmed before
    lead: str
    was_confirmed: bool

    # per turn
    prev_spec: dict
    extraction: dict | None
    rejected: dict[str, str]
    conflicts: list[str]
    side_question: str | None
    side_answer: str | None
    action: str
    fields: list[str]


def _spec(state: ChatState, key: str = "spec") -> TripSpec:
    return TripSpec(**state.get(key, {}))


def _dump(spec: TripSpec) -> dict:
    return spec.model_dump(mode="json")


def _notes(state: ChatState) -> Notes:
    return Notes(**state.get("notes") or {})


def _user_message(state: ChatState) -> str:
    return state["messages"][-1]["content"]


def _last_question(state: ChatState) -> str | None:
    if state.get("shown_reply"):
        return state["shown_reply"]
    for message in reversed(state["messages"][:-1]):
        if message["role"] == "assistant":
            return message["content"]
    return None


def _history(state: ChatState) -> list[dict]:
    earlier = state["messages"][:-1]
    if state.get("shown_reply") and earlier and earlier[-1]["role"] == "assistant":
        return [*earlier[:-1], {"role": "assistant", "content": state["shown_reply"]}]
    return earlier


def _pending(state: ChatState) -> str | None:
    if state.get("pending") != BARE_ACCOMMODATION:
        return state.get("pending")
    return ACCOMMODATION if bare_amount(Message(_user_message(state))) else None


def _next_asked(state: ChatState) -> list[str]:
    if state["action"] == "confirm":
        return _spec(state).missing_for_hotels()
    if state["action"] == "clarify":
        return state.get("asked") or []
    return state["fields"]


def _next_pending(state: ChatState) -> str | None:
    """Which field a bare amount in the next message would answer."""
    if _notes(state).new_budget:
        return None  # "5000 in total" answers our question about the trip budget
    if state["action"] == "confirm" and ACCOMMODATION in _next_asked(state):
        return BARE_ACCOMMODATION
    if ACCOMMODATION in state["fields"] and "budget_amount" not in state["fields"]:
        return ACCOMMODATION
    if state["action"] in ("redirect", "clarify"):
        return state.get("pending")  # still waiting for the same answer
    return None


def build_graph(
    llm: StructuredLLM,
    checkpointer: BaseCheckpointSaver | None = None,
    today: Callable[[], date] = date.today,
):
    async def extract_node(state: ChatState) -> dict:
        spec = _spec(state)
        message = Message(_user_message(state))
        found = form_note(_user_message(state)) or await extract(
            llm,
            _user_message(state),
            spec,
            today(),
            last_question=_last_question(state),
            history=_history(state),
        )
        if found is not None:
            found = tidy_extraction(
                found, _user_message(state), _pending(state), state.get("asked") or []
            )
            if answers_open_question(message, _notes(state), today()):
                found = found.model_copy(update={"message_type": "trip_info"})
            if only_gives_ages(_notes(state), message, state.get("asked") or [], spec.party_size):
                found = Extraction(message_type="trip_info")
        return {
            "spec": _dump(spec),
            "prev_spec": _dump(spec),
            "confirmed": state.get("confirmed", False),
            "extraction": found.model_dump(mode="json") if found else None,
            "rejected": {},
            "conflicts": [],
            "side_question": None,
            "side_answer": None,
            "fields": [],
            "shown_reply": None,
            "children": not message.says_no_children and (
                state.get("children", False) or message.mentions_children()
                or bool(message.words & FAMILY_WORDS) or bool(stated_child_ages(message))
            ),
            "lead": "",
            "was_confirmed": state.get("confirmed", False),
        }

    def fail_node(state: ChatState) -> dict:
        return {
            "action": "fail",
            "reply": FALLBACK,
            "messages": [{"role": "assistant", "content": FALLBACK}],
        }

    def merge_node(state: ChatState) -> dict:
        result = merge(
            _spec(state),
            Extraction(**state["extraction"]),
            _user_message(state),
            today(),
            pending=_pending(state),
            asked=state.get("asked") or [],
            children=state["children"],
            notes=_notes(state),
        )
        return {
            "spec": _dump(result.spec),
            "notes": asdict(result.notes),
            "rejected": result.rejected,
            "conflicts": result.conflicts,
            "side_question": result.side_question,
        }

    def decide_node(state: ChatState) -> dict:
        merged = MergeResult(spec=_spec(state), rejected=state["rejected"], conflicts=state["conflicts"])
        decision = decide(
            merged,
            _spec(state, "prev_spec"),
            Extraction(**state["extraction"]),
            state.get("awaiting_confirmation", False),
            today(),
            already_confirmed=state.get("confirmed", False),
        )
        return {
            "spec": _dump(decision.spec),
            "action": decision.action,
            "fields": decision.fields,
            "conflicts": decision.conflicts,
            "rejected": decision.rejected,
            "awaiting_confirmation": decision.awaiting_confirmation,
            # an unrelated question doesn't undo the confirmation
            "confirmed": decision.action == "confirmed" or (
                decision.action == "redirect" and not decision.fields and state.get("confirmed", False)
            ),
        }

    async def side_answer_node(state: ChatState) -> dict:
        earlier = [m["content"] for m in state["messages"][:-1] if m["role"] == "user"]
        return {
            "side_answer": await answer_side_question(
                llm, state["side_question"], _spec(state), earlier[-1] if earlier else None
            )
        }

    def needs_side_answer(state: ChatState) -> str:
        return "side_answer" if state.get("side_question") else "reply"

    def reply_node(state: ChatState) -> dict:
        extraction = Extraction(**state["extraction"])
        decision = Decision(
            action=state["action"],
            spec=_spec(state),
            fields=state["fields"],
            conflicts=state["conflicts"],
            rejected=state["rejected"],
            awaiting_confirmation=state["awaiting_confirmation"],
        )
        reply = build_reply(
            decision,
            _spec(state, "prev_spec"),
            extraction.message_type,
            state.get("ask_counts", {}),
            unclear=extraction.unclear,
            side_answer=state.get("side_answer"),
            user_message=_user_message(state),
            # asking a side question or answering a part isn't ignoring ours, so don't count it
            count_asks=not state.get("side_question") and state["spec"] == state["prev_spec"],
        )
        lead = ""
        if state["action"] == "confirmed":
            lead = confirmed_lead(
                _spec(state, "prev_spec"), _spec(state), _user_message(state), state.get("side_answer")
            )
        return {
            "reply": reply.text,
            "ask_counts": reply.ask_counts,
            "pending": _next_pending(state),
            "asked": _next_asked(state),
            "lead": lead,
            "messages": [{"role": "assistant", "content": reply.text}],
        }

    graph = StateGraph(ChatState)
    graph.add_node("extract", extract_node)
    graph.add_node("fail", fail_node)
    graph.add_node("merge", merge_node)
    graph.add_node("decide", decide_node)
    graph.add_node("side_answer", side_answer_node)
    graph.add_node("reply", reply_node)

    graph.add_edge(START, "extract")
    graph.add_conditional_edges(
        "extract", lambda s: "fail" if s["extraction"] is None else "merge", ["fail", "merge"]
    )
    graph.add_edge("merge", "decide")
    graph.add_conditional_edges("decide", needs_side_answer, ["side_answer", "reply"])
    graph.add_edge("side_answer", "reply")
    graph.add_edge("fail", END)
    graph.add_edge("reply", END)

    return graph.compile(checkpointer=checkpointer or InMemorySaver())


def _config(session_id: str) -> dict:
    return {"configurable": {"thread_id": session_id}}


async def run_turn(
    graph, session_id: str, message: str, user_id: str | None = None, preferences: dict | None = None
) -> ChatState:
    turn: ChatState = {"messages": [{"role": "user", "content": message}]}
    if user_id:
        turn["user_id"] = user_id
    if preferences:
        turn["preferences"] = preferences
    # one save per turn is enough; the default saves after every step
    return await graph.ainvoke(turn, config=_config(session_id), durability="exit")


async def note_shown_reply(
    graph, session_id: str, reply: str, pending: str | None = None, asked: list[str] | None = None
) -> None:
    """Record the reply the traveller saw, so the next message is read as its answer."""
    await graph.aupdate_state(
        _config(session_id), {"shown_reply": reply, "pending": pending, "asked": asked or []}, as_node="reply"
    )
