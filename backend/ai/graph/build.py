from langgraph.graph import END, START, StateGraph

from backend.ai.graph import nodes
from backend.ai.graph.state import TriageState


def build_graph(checkpointer):
    g = StateGraph(TriageState)
    g.add_node("load_image", nodes.load_image)
    g.add_node("vision_verify", nodes.vision_verify)
    g.add_node("retrieve_policy", nodes.retrieve_policy)
    g.add_node("risk_score", nodes.risk_score)
    g.add_node("governance_gate", nodes.governance_gate)
    g.add_node("persist_and_notify", nodes.persist_and_notify)
    g.add_node("await_review", nodes.await_review)
    g.add_node("post_review", nodes.post_review)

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
