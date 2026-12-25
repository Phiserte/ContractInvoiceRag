"""One generic LangGraph loop that runs any AgentSpec: model -> tools -> model."""
import json
from typing import Annotated

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import InjectedToolCallId, StructuredTool, tool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import InjectedState, ToolNode
from langgraph.types import Command

from contract_checker.agents.config import Settings
from contract_checker.observability import event, span, tally
from contract_checker.agents.registry import AGENTS, AgentSpec
from contract_checker.agents.schemas import AuditReport, LineFinding, Status
from contract_checker.agents.tools import TOOLS
from contract_checker.tools.invoices import get_invoice


def dump(message) -> dict:
    """A message as it is logged."""
    fields = {"type": message.type, "text": message.content if message.type != "ai" else message.text,
              "name": message.name, "tool_call_id": getattr(message, "tool_call_id", None),
              "tool_calls": getattr(message, "tool_calls", None)}
    return {k: v for k, v in fields.items() if v}


def stop_problem(metadata: dict) -> str | None:
    """Why a reply must not be used: cut off, refused or blocked. None if it is fine."""
    if metadata.get("stop_reason") in ("refusal", "max_tokens"):  # Anthropic
        return metadata["stop_reason"]
    if metadata.get("finish_reason") not in (None, "", "STOP", "stop", "tool_calls"):  # Gemini and others
        return metadata["finish_reason"]
    if metadata.get("normalized_finish_reason") in ("length", "content_filter"):  # Gemini blocked prompt
        return metadata["normalized_finish_reason"]
    return None


def without_repeated_clauses(messages: list) -> list:
    """The messages with contract text that was already sent replaced by a pointer to it.

    Searches often return the same clause, and every message is resent on each model call.
    The first copy stays as it is, so nothing the model has seen is lost.
    """
    seen, out = set(), []
    for m in messages:
        if isinstance(m, ToolMessage) and m.name in ("load_invoice", "search_contract") and m.status != "error":
            data, changed = json.loads(m.content), False
            for hit in data["clauses"] if m.name == "load_invoice" else data:
                if hit["text"] in seen:
                    hit["text"], changed = "(same clause as in an earlier result above)", True
                else:
                    seen.add(hit["text"])
            if changed:
                m = m.model_copy(update={"content": json.dumps(data, ensure_ascii=False)})
        out.append(m)
    return out


class State(MessagesState):
    invoice_id: str
    report: dict | None
    failure: str | None


@tool
def submit_report(verdict: Status, lines: list[LineFinding], summary: str,
                  invoice_id: Annotated[str, InjectedState("invoice_id")],
                  tool_call_id: Annotated[str, InjectedToolCallId]) -> Command:
    """Submit the final audit. Include exactly one entry per invoice line."""
    expected = sorted(l["line_no"] for l in get_invoice(invoice_id)["lines"])
    got = sorted(l.line_no for l in lines)
    if got != expected:
        raise ValueError(f"need one entry for each of lines {expected}, got {got}")
    statuses = {l.status for l in lines}
    if verdict == "correct" and statuses != {"correct"}:
        raise ValueError("verdict cannot be 'correct' while a line is not")
    report = AuditReport(verdict=verdict, lines=lines, summary=summary).model_dump()
    return Command(update={"report": report,
                           "messages": [ToolMessage("Report accepted.", tool_call_id=tool_call_id)]})


def make_spawn_tool(spec: AgentSpec, model, settings: Settings) -> StructuredTool:
    """A tool that runs another registered agent with a fresh context and returns its answer."""
    menu = "\n".join(f"- {n}: {AGENTS[n].description}" for n in spec.spawns)

    def spawn_agent(agent_name: str, task: str,
                    messages: Annotated[list, InjectedState("messages")]) -> str:
        if agent_name not in spec.spawns:
            raise ValueError(f"agent_name must be one of {list(spec.spawns)}")
        used = sum(c["name"] == "spawn_agent" for m in messages if isinstance(m, AIMessage) for c in m.tool_calls)
        if used > settings.max_spawns:
            raise ValueError(f"spawn limit of {settings.max_spawns} reached; use your own tools")
        child = build_graph(AGENTS[agent_name], model, settings)
        with span("agent", agent=agent_name, task=task, bind={"agent": agent_name}) as out:
            result = child.invoke(initial_state(task), {"recursion_limit": settings.max_steps})
            if result.get("failure"):
                raise RuntimeError(result["failure"])
            out["result"] = result["messages"][-1].text
        return out["result"]

    return StructuredTool.from_function(
        spawn_agent, description=f"Start a helper agent for a focused sub-task. Available:\n{menu}")


def initial_state(task: str, invoice_id: str = "") -> dict:
    return {"messages": [HumanMessage(task)], "invoice_id": invoice_id, "report": None, "failure": None}


def build_graph(spec: AgentSpec, model, settings: Settings):
    if any(AGENTS[n].spawns for n in spec.spawns):
        raise ValueError("spawned agents must not spawn further agents")
    tools = [TOOLS[n] for n in spec.tools]
    if spec.spawns:
        tools.append(make_spawn_tool(spec, model, settings))
    if spec.reports:
        tools.append(submit_report)
    bound = model.bind_tools(tools)

    def call_model(state: State):
        messages = without_repeated_clauses(state["messages"])
        # Log what is new since the last reply; with the earlier events this is the whole prompt.
        last = max((n for n, m in enumerate(messages) if isinstance(m, AIMessage)), default=-1)
        with span("model_call", agent=spec.name, input_messages=len(messages),
                  system_prompt=spec.prompt if last < 0 else None,
                  input=[dump(m) for m in messages[last + 1:]]) as out:
            reply = bound.invoke([SystemMessage(spec.prompt), *messages])
            metadata = reply.response_metadata
            problem = stop_problem(metadata)
            tally(reply.usage_metadata)
            out.update(model=metadata.get("model_name"),
                       stop_reason=metadata.get("stop_reason") or metadata.get("finish_reason"),
                       usage=reply.usage_metadata, response_metadata=metadata, text=reply.text or None,
                       tool_calls=reply.tool_calls,
                       # these ids reappear on the tool events, linking each tool call to its cause
                       requested_tools=[{"tool_call_id": c["id"], "tool": c["name"]} for c in reply.tool_calls])
        if problem:  # never run tool calls from a cut-off or declined reply
            return {"failure": f"model stopped: {problem}"}
        return {"messages": [reply]}

    def traced_tool(request, execute):
        call = request.tool_call
        with span("tool", agent=spec.name, tool=call["name"], tool_call_id=call["id"],
                  args=call["args"]) as out:
            result = execute(request)
            message = result if isinstance(result, ToolMessage) else result.update["messages"][-1]
            out.update(status="error" if message.status == "error" else "ok", result=message.content)
        return result

    def remind(state: State):
        return {"messages": [HumanMessage("Finish by calling submit_report.")]}

    def after_model(state: State):
        if state.get("failure"):
            return END
        if state["messages"][-1].tool_calls:
            return "tools"
        if spec.reports:
            reminded = any(m.type == "human" and m.content == "Finish by calling submit_report."
                           for m in state["messages"])
            return END if reminded else "remind"
        return END

    graph = StateGraph(State)
    graph.add_node("model", call_model)
    # A failing tool becomes an error message the model can react to, instead of a crash.
    graph.add_node("tools", ToolNode(tools, handle_tool_errors=lambda e: f"Tool error: {e}",
                                 wrap_tool_call=traced_tool))
    graph.add_node("remind", remind)
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", after_model, ["tools", "remind", END])
    graph.add_conditional_edges("tools", lambda s: END if s.get("report") else "model", ["model", END])
    graph.add_edge("remind", "model")
    return graph.compile()
