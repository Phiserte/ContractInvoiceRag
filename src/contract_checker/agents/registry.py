"""Agent registry: one YAML file per agent in definitions/. Adding an agent needs no change here.

Fields: name, description, prompt, tools (names from tools.TOOLS), and optionally
spawns (agents it may start; those must not spawn) and submits (the tool it must finish with).
"""
from dataclasses import dataclass
from pathlib import Path

import yaml

DEFINITIONS = Path(__file__).with_name("definitions")


@dataclass(frozen=True)
class AgentSpec:
    name: str
    description: str  # shown to an agent that may spawn this one
    prompt: str
    tools: tuple[str, ...]
    spawns: tuple[str, ...] = ()
    submits: str | None = None


def load(path: Path) -> AgentSpec:
    data = yaml.safe_load(path.read_text())
    try:
        spec = AgentSpec(**{**data, "tools": tuple(data["tools"]), "spawns": tuple(data.get("spawns", ()))})
    except (KeyError, TypeError) as e:
        raise ValueError(f"{path.name}: {e}") from e
    if spec.name != path.stem:
        raise ValueError(f"{path.name}: name must be {path.stem!r}")
    return spec


AGENTS = {s.name: s for s in map(load, sorted(DEFINITIONS.glob("*.yaml")))}
for _spec in AGENTS.values():
    if unknown := set(_spec.spawns) - set(AGENTS):
        raise ValueError(f"{_spec.name} spawns unknown agents: {sorted(unknown)}")
