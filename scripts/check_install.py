"""Install check: import strands, build an Agent without calling any model."""
import sys
from importlib.metadata import version

try:
    import strands
    from strands import Agent

    print("strands-agents version:", version("strands-agents"))
    agent = Agent(model="placeholder-model-id", callback_handler=None)  # no model call, no network
    print("Agent built:", type(agent).__name__)
    import contract_checker  # noqa: F401  (editable install)
    from strands.tools.mcp import MCPClient  # noqa: F401  (MCP client built in)
    import ollama, anthropic  # noqa: F401  (provider extras)
    print("PASS")
except Exception as e:
    print("FAIL:", repr(e))
    sys.exit(1)
