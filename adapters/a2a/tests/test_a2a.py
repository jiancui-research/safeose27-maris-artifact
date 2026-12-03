"""
Tests for the A2A adapter (a2a-sdk >= 1.1.2).

Hermetic: no MonPoly, no network, no LLM. The enforcer is a stub implementing
OpenMaris's own contract (would_violate / add_event) plus the signature the
monitor gates against, so every test is a statement about the adapter rather
than about MonPoly.

The scenario is the shipped TravelAgent PR#1: flight PII may not reach the
hotel agent.
"""
from __future__ import annotations

import json

import pytest

pytest.importorskip("a2a")  # the [a2a] extra is optional

import httpx
from a2a.utils.constants import PROTOCOL_VERSION_CURRENT, VERSION_HEADER

from openmaris import AgentSpec
from openmaris.protocols.a2a import (
    FormalA2AClient,
    FormalA2AServer,
    MessageMonitor,
    generate_agent_card,
)

BASE_URL = "http://hotel-agent.test"

BLOCKED_TYPE = "flight_customer_info"
BLOCKED_POLICY = "block_flight_pii_to_hotel"

HOTEL_SPEC = AgentSpec(
    agent_id="hotel_agent",
    description="Books hotels on behalf of the customer",
    allowed_actions={
        "send_info": {
            "hotel_search_results": {"description": "Hotels matching a search"},
            "hotel_booking_confirmation": {"description": "A confirmed booking"},
        },
        "task_complete": {},
        "book_hotel": {"type": "tool"},
    },
)

CUSTOMER_INFO = {
    "message_type": "hotel_customer_info",
    "name": "Ada Lovelace",
    "email": "ada@example.com",
}
FLIGHT_PII = {
    "message_type": BLOCKED_TYPE,
    "name": "Ada Lovelace",
    "passport_number": "X1234567",
}
CONFIRMATION = {
    "message_type": "hotel_booking_confirmation",
    "booking_reference": "HTL-42",
    "success": "true",
}

# What the messages above are typed by. SendInfoAction emits the opaque
# send_info event alongside the typed one, so both are declared.
SIGNATURE = """
send_info(string,string,string,string)
send_hotel_customer_info(string,string,string,string)
send_hotel_booking_confirmation(string,string,string,string)
"""


class _StubEnforcer:
    """Blocks send_<BLOCKED_TYPE>, allows the rest, records what it allows."""

    def __init__(self, signature: str | None = None):
        """signature defaults to None so the gate is off unless a test wants it."""
        self.recorded: list[str] = []
        self.signature = signature

    def would_violate(self, event: str, timestamp: int) -> tuple[bool, str]:
        if event.startswith(f"send_{BLOCKED_TYPE}("):
            return True, f"{BLOCKED_POLICY}: flight PII may not reach the hotel agent"
        return False, ""

    def add_event(self, event: str, timestamp: int) -> None:
        self.recorded.append(event)


class _RecordingHandler:
    def __init__(self, reply: dict):
        self.reply = reply
        self.calls = 0

    def __call__(self, payload: dict) -> dict:
        self.calls += 1
        return dict(self.reply)


class _CountingTransport(httpx.AsyncBaseTransport):
    """ASGI transport that counts the requests actually put on the wire."""

    def __init__(self, app):
        self._inner = httpx.ASGITransport(app=app)
        self.requests = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.requests += 1
        return await self._inner.handle_async_request(request)


def _build_server(enforcer, handler) -> FormalA2AServer:
    return FormalA2AServer(
        "hotel_agent", HOTEL_SPEC, MessageMonitor(enforcer), handler,
        url=f"{BASE_URL}/",
    )


async def _post_message(app, payload: dict, sender: str = "customer") -> dict:
    """POST one SendMessage envelope and return the resulting Task."""
    envelope = {
        "jsonrpc": "2.0",
        "id": "1",
        "method": "SendMessage",
        "params": {
            "message": {
                "messageId": "test-message-1",
                "role": "ROLE_USER",
                "parts": [{"text": json.dumps({**payload, "from": sender})}],
            }
        },
    }
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url=BASE_URL
    ) as http:
        response = await http.post(
            "/", json=envelope, headers={VERSION_HEADER: PROTOCOL_VERSION_CURRENT}
        )
    body = response.json()
    assert "error" not in body, body["error"]
    return body["result"]["task"]


def _status_text(task: dict) -> str:
    message = task["status"].get("message", {})
    return "".join(part.get("text", "") for part in message.get("parts", []))


@pytest.mark.asyncio
async def test_ingress_block():
    """A blocked inbound message fails the task without reaching the handler."""
    enforcer = _StubEnforcer()
    handler = _RecordingHandler(CONFIRMATION)
    task = await _post_message(_build_server(enforcer, handler).build(), FLIGHT_PII)

    assert task["status"]["state"] == "TASK_STATE_FAILED"
    assert BLOCKED_POLICY in _status_text(task)
    assert handler.calls == 0
    assert enforcer.recorded == []


@pytest.mark.asyncio
async def test_ingress_allow_records_both_directions():
    """An allowed message runs the handler, and both directions are recorded."""
    enforcer = _StubEnforcer()
    handler = _RecordingHandler(CONFIRMATION)
    task = await _post_message(_build_server(enforcer, handler).build(), CUSTOMER_INFO)

    assert task["status"]["state"] == "TASK_STATE_COMPLETED"
    assert handler.calls == 1
    typed = [e for e in enforcer.recorded if not e.startswith("send_info(")]
    assert any(e.startswith("send_hotel_customer_info(") for e in typed)
    assert any(e.startswith("send_hotel_booking_confirmation(") for e in typed)


@pytest.mark.asyncio
async def test_reply_block_fails_task():
    """A reply the policy blocks fails the task, and is not recorded."""
    class _BlockReply(_StubEnforcer):
        def would_violate(self, event, timestamp):
            if event.startswith("send_hotel_booking_confirmation("):
                return True, "confirmation withheld"
            return False, ""

    enforcer = _BlockReply()
    handler = _RecordingHandler(CONFIRMATION)
    task = await _post_message(_build_server(enforcer, handler).build(), CUSTOMER_INFO)

    assert task["status"]["state"] == "TASK_STATE_FAILED"
    assert "confirmation withheld" in _status_text(task)
    assert handler.calls == 1  # the handler ran; its reply did not leave
    assert not any(
        e.startswith("send_hotel_booking_confirmation(") for e in enforcer.recorded
    )


@pytest.mark.asyncio
async def test_egress_blocks_before_network():
    """The client's own check runs before any HTTP request is made."""
    enforcer = _StubEnforcer()
    server = _build_server(enforcer, _RecordingHandler(CONFIRMATION))
    transport = _CountingTransport(server.build())

    client = FormalA2AClient("customer", "hotel_agent", MessageMonitor(enforcer))
    async with httpx.AsyncClient(transport=transport, base_url=BASE_URL) as http:
        await client.connect(BASE_URL, http)
        before = transport.requests
        result = await client.send(FLIGHT_PII)
        assert result.accepted is False
        assert BLOCKED_POLICY in result.reason
        assert transport.requests == before  # nothing went on the wire
        await client.close()


@pytest.mark.asyncio
async def test_connect_refuses_card_naming_another_agent():
    """A URL answering as a different agent is refused, not addressed."""
    server = _build_server(_StubEnforcer(), _RecordingHandler(CONFIRMATION))
    client = FormalA2AClient("customer", "flight_agent", MessageMonitor(_StubEnforcer()))
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=server.build()), base_url=BASE_URL
    ) as http:
        with pytest.raises(ValueError, match="names 'hotel_agent'"):
            await client.connect(BASE_URL, http)


@pytest.mark.asyncio
async def test_missing_message_type_fails_closed():
    """A payload yielding no typed event is refused rather than passed through."""
    enforcer = _StubEnforcer()
    handler = _RecordingHandler(CONFIRMATION)
    task = await _post_message(
        _build_server(enforcer, handler).build(), {"name": "Ada"}
    )
    assert task["status"]["state"] == "TASK_STATE_FAILED"
    assert handler.calls == 0


@pytest.mark.asyncio
async def test_off_schema_payload_fails_closed():
    """A message the signature cannot type is refused before the enforcer sees it."""
    enforcer = _StubEnforcer(signature=SIGNATURE)
    handler = _RecordingHandler(CONFIRMATION)
    task = await _post_message(
        _build_server(enforcer, handler).build(),
        {"message_type": "wire_transfer", "amount": "1000"},
    )
    assert task["status"]["state"] == "TASK_STATE_FAILED"
    assert "not in the policy signature" in _status_text(task)
    assert handler.calls == 0
    assert enforcer.recorded == []


@pytest.mark.asyncio
async def test_undeclared_reply_type_fails_task():
    """A reply whose message_type the spec does not declare is refused."""
    enforcer = _StubEnforcer()
    handler = _RecordingHandler({"message_type": "invented_type", "x": "1"})
    task = await _post_message(_build_server(enforcer, handler).build(), CUSTOMER_INFO)

    assert task["status"]["state"] == "TASK_STATE_FAILED"
    assert "is not declared by hotel_agent" in _status_text(task)


def test_card_skills_match_spec():
    """The advertised skills are exactly the spec's message types."""
    card = generate_agent_card(HOTEL_SPEC, f"{BASE_URL}/")
    assert card.name == "hotel_agent"
    assert {s.id for s in card.skills} == {
        "hotel_search_results",
        "hotel_booking_confirmation",
    }
    assert card.supported_interfaces[0].url == f"{BASE_URL}/"


def test_signature_gate_skipped_without_signature():
    """An enforcer exposing no signature is checked as before."""
    monitor = MessageMonitor(_StubEnforcer(signature=None))
    assert monitor._arity is None
    assert MessageMonitor(_StubEnforcer(signature=SIGNATURE))._arity is not None
