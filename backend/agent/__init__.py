"""Shared Codex project-agent primitives."""
from .tools import TOOLS

def __getattr__(name):
    if name == 'ProjectAgentSession':
        from .session import ProjectAgentSession
        return ProjectAgentSession
    raise AttributeError(name)

__all__ = ["ProjectAgentSession", "TOOLS"]
