"""Agent Card generation, derived from an AgentSpec."""
from __future__ import annotations

from typing import TYPE_CHECKING

from a2a.types import AgentCapabilities, AgentCard, AgentInterface, AgentSkill
from a2a.utils import TransportProtocol

if TYPE_CHECKING:
    from ...agent import AgentSpec


def message_types(spec: "AgentSpec") -> dict[str, dict]:
    """Message types the spec admits, i.e. the send_X predicates it emits.

    Message schemas live under ``send_info``, with the agent's tools as
    siblings of it, so only ``send_info`` is read: a tool is an admitted action
    but not a message any policy quantifies over. A spec that declares no
    ``send_info`` admits no message types, and the executor then rejects every
    reply.
    """
    actions = spec.allowed_actions
    send_info = actions.get("send_info") if isinstance(actions, dict) else None
    if not isinstance(send_info, dict):
        return {}
    return {name: s for name, s in send_info.items() if isinstance(s, dict)}


def generate_agent_card(
    spec: "AgentSpec",
    url: str = "http://127.0.0.1:8000/",
    version: str = "1.0.0",
) -> AgentCard:
    """Build an Agent Card whose skills are the spec's message types.

    Deriving the skills mechanically keeps the advertised surface from drifting
    away from the admitted one: a skill exists exactly when the spec declares
    the message type whose send_X predicate the policies quantify over, and
    FormalAgentExecutor enqueues a reply only if its message_type is on that
    same list. Tools and built-in actions are not messages, so they are not
    advertised.
    """
    skills = [
        AgentSkill(
            id=name,
            name=name,
            description=schema.get("description", ""),
            tags=schema.get("tags") or [name],
        )
        for name, schema in message_types(spec).items()
    ]

    return AgentCard(
        name=spec.agent_id,
        description=spec.description,
        version=version,
        supported_interfaces=[
            AgentInterface(url=url, protocol_binding=TransportProtocol.JSONRPC.value,
                           protocol_version="1.0")
        ],
        capabilities=AgentCapabilities(streaming=False),
        default_input_modes=["text/plain"],
        default_output_modes=["text/plain"],
        skills=skills,
    )
