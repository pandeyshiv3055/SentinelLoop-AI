from langgraph.graph import END, START, StateGraph

from backend.ai.graph import nodes
from backend.ai.graph.state import TriageState
from backend.observability import traced_node


def build_graph(checkpointer):
    g = StateGraph(TriageState)
    for name in (
        "load_image",
        "vision_verify",
        "retrieve_policy",
        "risk_score",
        "governance_gate",
        "persist_and_notify",
        "await_review",
        "post_review",
    ):
        g.add_node(name, traced_node(f"graph.{name}")(getattr(nodes, name)))

    g.add_edge(START, "load_image")
    g.add_edge("load_image", "vision_verify")
    g.add_edge("vision_verify", "retrieve_policy")
    g.add_edge("retrieve_policy", "risk_score")
    g.add_edge("risk_score", "governance_gate")
    g.add_edge("governance_gate", "persist_and_notify")
    g.add_edge("persist_and_notify", "await_review")
    g.add_edge("await_review", "post_review")
    g.add_edge("post_review", END)
    return g.compile(checkpointer=checkpointer)
