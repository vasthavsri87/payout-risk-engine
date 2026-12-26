"""Tool selection is policy-driven so the investigation is reproducible offline."""

from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class Case(TypedDict, total=False):
    facts: dict
    evidence: dict
    decision: dict


def reconcile(f):
    expected = "settle" if f["mode"] == "dispute" else "reserve"
    return f"Expected {expected} entry. Found {f['entries'].count(expected)}. Amount USD {f['cents'] / 100:,.2f}."


def activity(f):
    return f"{f['prior']} earlier payouts in the previous minute. {f['similar']} earlier same-amount payouts in the previous 24 hours."


def identity(f):
    return f"Account age {f['age']} days. Destination {f['destination']}. Device {'changed' if f['device'] else 'unchanged'}."


def claim(f):
    if f["reason"] == "duplicate":
        return (
            "Check matching transfer references."
            if f["similar"]
            else "No earlier matching amount in 24h. Request both receipts."
        )
    if f["reason"] == "unauthorized":
        return "Verify account ownership and compare device history."
    return "Compare the simulated settlement entry with the recipient's statement."


TOOLS = {
    "ledger": reconcile,
    "activity": activity,
    "identity": identity,
    "claim": claim,
}


def plan(state):
    f = state["facts"]
    todo = ["ledger", "activity"]
    if f["mode"] == "review" or f["reason"] == "unauthorized":
        todo.append("identity")
    if f["mode"] == "dispute":
        todo.append("claim")
    return next((name for name in todo if name not in state["evidence"]), "human")


def collect(state):
    name = plan(state)
    return {"evidence": {**state["evidence"], name: TOOLS[name](state["facts"])}}


def human(state):
    decision = interrupt({"case": state["facts"], "evidence": state["evidence"]})
    return {"decision": decision}


def build(saver):
    graph = StateGraph(Case)
    graph.add_node("collect", collect)
    graph.add_node("human", human)
    graph.add_edge(START, "collect")
    graph.add_conditional_edges(
        "collect", plan, {**dict.fromkeys(TOOLS, "collect"), "human": "human"}
    )
    graph.add_edge("human", END)
    return graph.compile(checkpointer=saver)


def advance(graph, thread, facts, verdict=None):
    config = {"configurable": {"thread_id": thread}}
    snap = graph.get_state(config)
    if not snap.values:
        graph.invoke({"facts": facts, "evidence": {}}, config)
    elif snap.next and not snap.interrupts:
        graph.invoke(None, config)
    snap = graph.get_state(config)
    if verdict and snap.interrupts:
        graph.invoke(Command(resume=verdict), config)
        snap = graph.get_state(config)
    if not snap.interrupts and not snap.values.get("decision"):
        raise RuntimeError("Investigation did not reach a valid checkpoint")
    return snap.values
