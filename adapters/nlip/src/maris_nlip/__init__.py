"""Sender-side OpenMaris enforcement for structured NLIP over HTTP."""

from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from time import perf_counter_ns

import httpx

from openmaris.message_monitor import MessageMonitor

PayloadValidator = Callable[[dict], dict]


def structured_message(payload: dict) -> dict:
    """Wrap one application object in the supported NLIP envelope."""
    return {"format": "structured", "subformat": "JSON", "content": payload}


def validate_envelope(message: dict, validate: PayloadValidator) -> dict:
    """Apply the application schema to the one supported content path."""
    if not isinstance(message, dict) or set(message) != {"format", "subformat", "content"}:
        raise ValueError("unsupported NLIP fields or additional submessages")
    if message["format"] != "structured" or message["subformat"] != "JSON":
        raise ValueError("expected an NLIP structured JSON message")
    if not isinstance(message["content"], dict):
        raise ValueError("expected an application JSON object")
    return validate(deepcopy(message["content"]))


@dataclass(frozen=True)
class SendResult:
    allowed: bool
    reason: str
    check_ns: int
    response: httpx.Response | None = None


class NLIPClient:
    """Send through a trusted mapping from principal to fixed endpoint.

    Network errors are raised. An allow is recorded as an authorized send
    attempt, so delivery evidence belongs to the receiving service.
    """

    def __init__(
        self,
        sender: str,
        endpoints: Mapping[str, str],
        monitor: MessageMonitor,
        validate: PayloadValidator,
        http: httpx.AsyncClient,
    ):
        self._sender = sender
        self._endpoints = {name: httpx.URL(url) for name, url in endpoints.items()}
        self._monitor = monitor
        self._validate = validate
        self._http = http
        for url in self._endpoints.values():
            loopback = url.host in ("localhost", "127.0.0.1", "::1")
            if (url.scheme != "https" and not (url.scheme == "http" and loopback)
                    or not url.host or url.userinfo or url.query or url.fragment):
                raise ValueError("configure fixed HTTPS endpoints or loopback HTTP")

    async def send(
        self, recipient: str, message: dict, *, timestamp: int | None = None
    ) -> SendResult:
        start = perf_counter_ns()
        endpoint = self._endpoints.get(recipient)
        if endpoint is None:
            return SendResult(False, "unknown recipient", perf_counter_ns() - start)
        try:
            payload = validate_envelope(message, self._validate)
            request = self._http.build_request("POST", endpoint, json=structured_message(payload))
        except ValueError as exc:
            return SendResult(False, str(exc), perf_counter_ns() - start)

        allowed, reason, _ = await self._monitor.check(
            self._sender, recipient, payload, timestamp=timestamp
        )
        elapsed = perf_counter_ns() - start
        if not allowed:
            return SendResult(False, reason, elapsed)

        response = await self._http.send(request, follow_redirects=False)
        response.raise_for_status()
        return SendResult(True, "", elapsed, response)
