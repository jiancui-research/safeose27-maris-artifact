"""Call remote A2A agents, policy-checked before the network."""
from __future__ import annotations

import asyncio
import json
import logging
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Optional

from a2a.client import ClientConfig, create_client
from a2a.helpers import get_message_text, get_stream_response_text, new_text_message
from a2a.types import AgentCard, Role, SendMessageRequest, TaskState

from .monitor import FROM_FIELD, MessageMonitor

logger = logging.getLogger(__name__)


class A2ACallError(Exception):
    """A remote A2A call failed."""

    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.message = message
        self.data = data


@dataclass
class TaskResult:
    """Outcome of one remote call."""

    accepted: bool
    text: str = ""
    reason: str = ""
    artifacts: list[str] = field(default_factory=list)

    @property
    def success(self) -> bool:
        return self.accepted


class FormalA2AClient:
    """Sends messages to a remote A2A agent, policy-checked before the network.

    The check runs before any network call: a blocked payload never reaches an
    HTTP request. This is the sender's own enforcement. The receiver checks the
    same message again against its own history, because the callee does not
    trust the caller's enforcement. The reply is checked by the receiver on its
    way out, not again here on arrival.

    Usage::

        client = FormalA2AClient("customer", "hotel_agent", monitor)
        async with httpx.AsyncClient() as hx:
            await client.connect("http://127.0.0.1:8000", hx)
            result = await client.send({"message_type": ..., ...})
            await client.close()
    """

    def __init__(self, agent_id: str, peer_id: str, monitor: MessageMonitor):
        self.agent_id = agent_id
        self.peer_id = peer_id
        self.monitor = monitor
        self.card: Optional[AgentCard] = None
        self._client = None

    async def connect(self, base_url: str, httpx_client) -> None:
        """Resolve the peer's agent card and build the SDK client.

        The card is checked against ``peer_id`` before the client exists, so a
        URL that answers as some other agent is refused rather than addressed.
        ``peer_id`` is the recipient argument of every send_X event this client
        emits, and a recipient-keyed policy is only meaningful if that name is
        the agent actually reached. Like the sender's ``from`` field, the card
        is self-asserted and NOT authenticated; this binds the two claims to
        each other, and authentication belongs in the SDK's security schemes.

        Raises:
            ValueError: If the card names an agent other than ``peer_id``.
        """
        def verify_peer(card: AgentCard) -> None:
            if card.name != self.peer_id:
                raise ValueError(
                    f"agent card at {base_url} names '{card.name}', not the "
                    f"peer_id '{self.peer_id}' this client's events are keyed by"
                )
            self.card = card

        self._client = await create_client(
            base_url,
            ClientConfig(httpx_client=httpx_client, streaming=False),
            signature_verifier=verify_peer,
        )

    async def send(self, payload: dict, *, timestamp: int | None = None) -> TaskResult:
        """Check a message, then send it if the policy allows.

        ``accepted`` is False for both ends: this agent's own policy blocked it
        (nothing was sent and nothing recorded), or the peer's policy did,
        which the peer reports as a non-completed task.

        Raises:
            RuntimeError: If ``connect()`` has not been called. Checked before
                the policy check, so a send that cannot reach the wire records
                nothing: the history is what was sent, not what was intended.
        """
        if self._client is None:
            raise RuntimeError("connect() must be called before send()")

        payload = deepcopy(payload)
        if timestamp is None:
            allowed, reason, payload = await self.monitor.check(self.agent_id, self.peer_id, payload)
        else:
            allowed, reason, payload = await self.monitor.check(
                self.agent_id, self.peer_id, payload, timestamp=timestamp
            )
        if not allowed:
            return TaskResult(accepted=False, reason=reason)

        body = dict(payload)
        body[FROM_FIELD] = self.agent_id
        request = SendMessageRequest(
            message=new_text_message(json.dumps(body), role=Role.ROLE_USER)
        )

        chunks: list[str] = []
        final_task = None
        async for response in self._client.send_message(request):
            if response.HasField("task"):
                final_task = response.task
            text = get_stream_response_text(response)
            if text:
                chunks.append(text)

        if final_task is not None and (
            final_task.status.state != TaskState.TASK_STATE_COMPLETED
        ):
            # The peer mediates independently; its refusal is not our success.
            return TaskResult(
                accepted=False,
                reason=get_message_text(final_task.status.message) or "rejected by peer",
            )

        return TaskResult(accepted=True, text="\n".join(chunks), artifacts=chunks)

    async def close(self) -> None:
        """Close the SDK client."""
        if self._client is not None:
            await self._client.close()
            self._client = None

    def __repr__(self) -> str:
        return f"FormalA2AClient({self.agent_id} -> {self.peer_id})"


class A2AAgentBinder:
    """Binds remote A2A agents to a local agent as named peers.

    Each bound peer gets its own :class:`FormalA2AClient`, so every message to
    it is checked against the same enforcer and recorded in one history. The
    alias is the peer's agent id, which is what the policies name.
    """

    def __init__(self, local_agent_id: str, monitor: MessageMonitor):
        self.local_agent_id = local_agent_id
        self.monitor = monitor
        self.agents: dict[str, FormalA2AClient] = {}

    async def bind_agent(
        self, peer_id: str, url: str, httpx_client
    ) -> FormalA2AClient:
        """Bind one remote agent, verifying its card names ``peer_id``."""
        client = FormalA2AClient(self.local_agent_id, peer_id, self.monitor)
        await client.connect(url, httpx_client)
        self.agents[peer_id] = client
        return client

    async def send_to(self, peer_id: str, payload: dict) -> TaskResult:
        """Send to one bound peer."""
        if peer_id not in self.agents:
            raise KeyError(f"{peer_id!r} is not bound; call bind_agent() first")
        return await self.agents[peer_id].send(payload)

    async def close(self) -> None:
        """Close every bound client."""
        for client in self.agents.values():
            await client.close()
        self.agents.clear()

    def __repr__(self) -> str:
        return f"A2AAgentBinder({self.local_agent_id}, bound={list(self.agents)})"


async def bind_a2a_agents(
    local_agent_id: str,
    monitor: MessageMonitor,
    peers: dict[str, str],
    httpx_client,
) -> A2AAgentBinder:
    """Bind several remote agents at once.

    Args:
        peers: ``{peer_id: url}``. Each card must name its peer_id.
    """
    binder = A2AAgentBinder(local_agent_id, monitor)
    await asyncio.gather(
        *(binder.bind_agent(pid, url, httpx_client) for pid, url in peers.items())
    )
    return binder
