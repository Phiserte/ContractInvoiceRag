"""Limits on tool use, enforced by code. They count per request, so more model replies do not reset them."""
from langchain_core.messages import AIMessage

# Most calls of one tool while answering one request. Tools not listed have no limit of their own.
LIMITS = {"audit_invoice": 50, "onboard_contract": 3, "load_invoice": 3, "line_history": 30,
          "search_contract": 15, "calculate": 100}
REMINDER = "Finish by calling "  # sent by the graph itself, so it does not start a new request


def request_calls(messages: list, name: str) -> list[str]:
    """Ids of the calls of one tool since the person last asked for something, oldest first."""
    start = max((n for n, m in enumerate(messages)
                 if m.type == "human" and not str(m.content).startswith(REMINDER)), default=0)
    return [c["id"] for m in messages[start:] if isinstance(m, AIMessage) for c in m.tool_calls
            if c["name"] == name]


def over_limit(messages: list, call: dict) -> str | None:
    """Why this call must not run, or None."""
    limit = LIMITS.get(call["name"])
    if limit is None or call["id"] not in request_calls(messages, call["name"])[limit:]:
        return None
    return f"Blocked: at most {limit} {call['name']} calls for one request."
