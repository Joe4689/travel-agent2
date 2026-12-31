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
from agents.side_answer import answer_side_question, own_question
from agents.memory import ASK_TO_FORGET, answer_about_memory, memory_status, welcome, worth_remembering
from schemas.trip import Extraction, TripSpec
from services.memory import trip_preferences


ACCOMMODATION = "accommodation_budget_amount"
# the summary mentioned the hotel budget: "800" alone answers that, "make it 800" doesn't
BARE_ACCOMMODATION = "bare_accommodation_budget_amount"


class ChatState(TypedDict, total=False):
    messages: Annotated[list[dict], operator.add]
    # the logged-in account, never an ID from the request body
    user_id: str
    # services/memory.py TravelPreferences as loaded when the chat began
    preferences: dict
    # the fields that the trip started with because of them
    recalled: list[str]
    # what this message told us for the memory, such as "vegetarian food"
    noted: str
    # agents/memory.py memory_status(): what is remembered right now
    remembered: dict
    # what the model found worth remembering in this message; the chat service saves it
    to_remember: list[str]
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
    # what goes before our answer: "Welcome back!" and what we noted for the memory
    opening: str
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


def _open(opening: str, reply: str) -> str:
    if opening and reply.startswith("Hello!"):
        return f"Hello! {opening} {reply.removeprefix('Hello!').strip()}".strip()
    return f"{opening} {reply}".strip()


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
        started = {}
        if "prev_spec" not in state:
            # the first message about the trip: begin with what is remembered. Not earlier, because
            # the model could report the remembered values as if the message had said them
            remembered = trip_preferences(state.get("preferences"))
            spec = TripSpec(**remembered, from_memory=list(remembered))
            started = {"recalled": list(remembered)}
        about_memory = found.memory if found else None
        to_remember = worth_remembering(found.about_me, _user_message(state), spec) if found else []
        # who asks "do you remember me?" gets that answered instead
        opening = [welcome(state.get("preferences"))] if started and not about_memory else []
        if state.get("noted"):
            opening.append(f"Noted, and I'll remember it: {state['noted']}.")
        if (state.get("noted") or to_remember or about_memory) and found.message_type in ("off_topic", "greeting"):
            # "I'm vegetarian" is about the trip, although the form has no field for it
            found = found.model_copy(update={"message_type": "trip_info"})
        return {
            **started,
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
            "opening": " ".join(filter(None, opening)),
            "to_remember": to_remember,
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
        remembered = state.get("remembered") or memory_status(None)
        about_memory = state["extraction"].get("memory")
        if about_memory == "ask":
            return {"side_answer": await answer_about_memory(llm, _user_message(state), remembered)}
        if about_memory == "forget":
            return {"side_answer": ASK_TO_FORGET}
        earlier = [m["content"] for m in state["messages"][:-1] if m["role"] == "user"]
        return {
            "side_answer": await answer_side_question(
                llm, own_question(state["side_question"], _user_message(state)), _spec(state), earlier[-1] if earlier else None,
                about_me=remembered.get("tastes"),
            )
        }

    def needs_side_answer(state: ChatState) -> str:
        return "side_answer" if state.get("side_question") or state["extraction"].get("memory") else "reply"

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
            count_asks=not state.get("side_question") and not extraction.memory and state["spec"] == state["prev_spec"],
        )
        lead = ""
        if state["action"] == "confirmed":
            lead = confirmed_lead(
                _spec(state, "prev_spec"), _spec(state), _user_message(state), state.get("side_answer")
            )
            lead = _open(state["opening"], lead)
        text = reply.text if lead else _open(state["opening"], reply.text)
        return {
            "reply": text,
            "ask_counts": reply.ask_counts,
            "pending": _next_pending(state),
            "asked": _next_asked(state),
            "lead": lead,
            "messages": [{"role": "assistant", "content": text}],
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
    graph, session_id: str, message: str, user_id: str | None = None, preferences: dict | None = None,
    noted: str = "", remembered: dict | None = None,
) -> ChatState:
    turn: ChatState = {
        "messages": [{"role": "user", "content": message}], "noted": noted, "remembered": remembered or {},
    }
    if user_id:
        turn["user_id"] = user_id
    if preferences:
        turn["preferences"] = preferences
    # one save per turn is enough; the default saves after every step
    return await graph.ainvoke(turn, config=_config(session_id), durability="exit")


async def read_state(graph, session_id: str) -> ChatState:
    return (await graph.aget_state(_config(session_id))).values


async def note_memory(graph, session_id: str, **changes) -> None:
    """Record something about memory. The conversation itself stays where it was."""
    await graph.aupdate_state(_config(session_id), changes, as_node="reply")


def without_assumed(spec: TripSpec) -> TripSpec:
    """The trip without the values that only memory put there."""
    spec = spec.model_copy(deep=True)
    for name in spec.from_memory:
        setattr(spec, name, [] if name == "interests" else None)
    spec.from_memory = []
    return spec


async def note_shown_reply(
    graph, session_id: str, reply: str, pending: str | None = None, asked: list[str] | None = None
) -> None:
    """Record the reply the traveller saw, so the next message is read as its answer."""
    await graph.aupdate_state(
        _config(session_id), {"shown_reply": reply, "pending": pending, "asked": asked or []}, as_node="reply"
    )
