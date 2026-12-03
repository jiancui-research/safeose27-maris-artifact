"""Serve a formally verified agent over A2A JSON-RPC."""
from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING, Callable, Iterable, Optional

from a2a.helpers import new_task, new_text_message, new_text_part
from a2a.server.agent_execution import AgentExecutor, RequestContext
from a2a.server.events import EventQueue
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import create_agent_card_routes, create_jsonrpc_routes
from a2a.server.tasks import InMemoryTaskStore, TaskUpdater
from a2a.types import TaskState
from a2a.utils import DEFAULT_RPC_URL
from starlette.applications import Starlette

from .agent_card import generate_agent_card, message_types
from .monitor import FROM_FIELD, MessageMonitor

if TYPE_CHECKING:
    from ...agent import AgentSpec, FormalAgent


class FormalAgentExecutor(AgentExecutor):
    """AgentExecutor that mediates both the inbound message and the reply.

    The SDK's own extension point, so nothing reaches the handler without a
    policy decision first. Two checks per task:

    1. ingress - the peer's message, checked before the handler runs
    2. egress  - the handler's reply, checked before it is enqueued

    A message the policy blocks, one that is not a JSON object, one with no
    self-asserted ``from``, and one with no ``message_type`` all fail the task
    rather than proceeding.

    The reply is held to the spec as well as to the policy: its message_type
    must be one the agent declares. That is what keeps the advertised surface
    (the card's skills, derived from the same message types) equal to the
    admitted one.
    """

    def __init__(
        self,
        agent_id: str,
        monitor: MessageMonitor,
        handler: Callable[[dict], dict],
        declared_types: Iterable[str],
    ):
        self.agent_id = agent_id
        self.monitor = monitor
        self.handler = handler
        self.declared_types = list(declared_types)

    async def execute(self, context: RequestContext, event_queue: EventQueue) -> None:
        """Check the inbound message, run the handler, then check the reply."""
        # The SDK runs in task mode: the Task must be enqueued before any status
        # update, including the ones that report a policy block.
        if context.current_task is None:
            await event_queue.enqueue_event(
                new_task(context.task_id, context.context_id, TaskState.TASK_STATE_SUBMITTED)
            )
        updater = TaskUpdater(event_queue, context.task_id, context.context_id)

        try:
            payload = json.loads(context.get_user_input())
        except (TypeError, ValueError) as exc:
            await updater.failed(new_text_message(f"rejected: payload is not JSON ({exc})"))
            return

        if not isinstance(payload, dict):
            await updater.failed(new_text_message("rejected: payload is not a JSON object"))
            return

        peer = payload.pop(FROM_FIELD, None)
        if not peer:
            await updater.failed(
                new_text_message(f"rejected: payload has no '{FROM_FIELD}' field")
            )
            return

        allowed, reason, payload = await self.monitor.check(peer, self.agent_id, payload)
        if not allowed:
            await updater.failed(new_text_message(f"BLOCKED by policy: {reason}"))
            return

        await updater.start_work()

        try:
            reply = await asyncio.to_thread(self.handler, payload)
        except Exception as exc:  # surfaced as a task failure, not a 500
            await updater.failed(new_text_message(f"handler failed: {exc}"))
            return

        reply_type = reply.get("message_type") if isinstance(reply, dict) else None
        if reply_type not in self.declared_types:
            await updater.failed(new_text_message(
                f"rejected: reply message_type '{reply_type}' is not declared by "
                f"{self.agent_id}. Available: {self.declared_types}"
            ))
            return

        allowed, reason, reply = await self.monitor.check(self.agent_id, peer, reply)
        if not allowed:
            await updater.failed(new_text_message(f"BLOCKED by policy: {reason}"))
            return

        await updater.add_artifact([new_text_part(json.dumps(reply))], name="reply")
        await updater.complete()

    async def cancel(self, context: RequestContext, event_queue: EventQueue) -> None:
        """Cancel a running task."""
        updater = TaskUpdater(event_queue, context.task_id, context.context_id)
        await updater.cancel()


class FormalA2AServer:
    """Serves one formally verified agent over A2A JSON-RPC.

    Usage::

        monitor = MessageMonitor(enforcer)
        server = FormalA2AServer("hotel_agent", spec, monitor, handler)
        app = server.build()   # Starlette ASGI app, for tests
        server.run()           # or serve it with uvicorn

    The app is assembled from the SDK's route factories: the agent card at
    ``/.well-known/agent-card.json`` and JSON-RPC at ``DEFAULT_RPC_URL``.
    """

    def __init__(
        self,
        agent_id: str,
        spec: "AgentSpec",
        monitor: MessageMonitor,
        handler: Callable[[dict], dict],
        url: str = "http://127.0.0.1:8000/",
    ):
        self.agent_id = agent_id
        self.url = url
        self.card = generate_agent_card(spec, url)
        self.executor = FormalAgentExecutor(
            agent_id, monitor, handler, message_types(spec)
        )
        self._request_handler = DefaultRequestHandler(
            agent_executor=self.executor,
            task_store=InMemoryTaskStore(),
            agent_card=self.card,
        )

    @classmethod
    def from_agent(
        cls,
        agent: "FormalAgent",
        handler: Callable[[dict], dict],
        host: str = "127.0.0.1",
        port: int = 8080,
        url: Optional[str] = None,
    ) -> "FormalA2AServer":
        """Serve an existing FormalAgent, reusing its enforcer.

        The agent's own enforcer is threaded down unchanged, so a message that
        arrives over A2A is checked against the same history as one it sends
        locally. The reply function is explicit rather than taken from the
        agent, because what an agent replies to a remote peer is a deployment
        decision, and the executor holds it to the spec either way.
        """
        return cls(
            agent.agent_id,
            agent.spec,
            MessageMonitor(agent.monitor.policy_enforcer),
            handler,
            url=url or f"http://{host}:{port}/",
        )

    def build(self) -> Starlette:
        """Build the Starlette ASGI application."""
        return Starlette(
            routes=create_agent_card_routes(self.card)
            + create_jsonrpc_routes(self._request_handler, DEFAULT_RPC_URL)
        )

    def run(self, host: str = "127.0.0.1", port: int = 8000) -> None:
        """Serve the application with uvicorn."""
        try:
            import uvicorn
        except ImportError:
            raise ImportError(
                "uvicorn is required to run the A2A server. It ships in the "
                "optional [a2a] extra: install with 'uv sync --extra a2a'."
            )
        uvicorn.run(self.build(), host=host, port=port)
