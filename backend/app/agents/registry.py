"""Agent registry: name → agent class. Agents register themselves with `@register_agent`.

Built-in agents live in their own packages and are imported lazily (they import this module to
register, so importing them here at module load would be circular).
"""

from __future__ import annotations

import importlib
from typing import Any, TypeVar

from app.agents.common.base import BaseAgent

AgentClass = type[BaseAgent[Any, Any]]
A = TypeVar("A", bound=AgentClass)

AGENT_REGISTRY: dict[str, AgentClass] = {}

BUILTIN_AGENT_MODULES = (
    "app.agents.fundamental.agent",
    "app.agents.technical.agent",
    "app.agents.news_sentiment.agent",
    "app.agents.risk.agent",
    "app.agents.supervisor.agent",
)
_loaded = False


def load_builtin_agents() -> None:
    global _loaded
    if _loaded:
        return
    for module in BUILTIN_AGENT_MODULES:
        importlib.import_module(module)
    _loaded = True


def register_agent(cls: A) -> A:
    if cls.name in AGENT_REGISTRY and AGENT_REGISTRY[cls.name] is not cls:
        raise ValueError(f"agent name {cls.name!r} is already registered")
    AGENT_REGISTRY[cls.name] = cls
    return cls


def unregister_agent(name: str) -> None:
    AGENT_REGISTRY.pop(name, None)


def get_agent_class(name: str) -> AgentClass:
    load_builtin_agents()
    return AGENT_REGISTRY[name]


def list_agents() -> list[dict[str, Any]]:
    load_builtin_agents()
    return [AGENT_REGISTRY[n].describe() for n in sorted(AGENT_REGISTRY)]
