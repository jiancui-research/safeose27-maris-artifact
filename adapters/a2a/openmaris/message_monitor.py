"""Typed, protocol-independent policy checks for outgoing and incoming messages."""
from __future__ import annotations

import asyncio
import re
import time
from threading import Lock
from typing import Any, Optional

from .action import SendInfoAction

# Envelope key carrying the self-asserted sender id. Removed before the
# SendInfoAction is built so it never becomes a predicate argument.
FROM_FIELD = "from"

# Rejection reason when a payload produces no MFOTL event at all.
NO_EVENT_REASON = (
    "no 'message_type': the payload yields no typed MFOTL event, "
    "so it would travel unpoliced"
)

# SendInfoAction always emits this opaque event alongside the typed send_X one.
# It carries the whole payload as a single JSON string, so no policy can
# quantify over a field of it; on its own it is not enforcement.
OPAQUE_PREDICATE = "send_info"

_SIG_LINE = re.compile(r"^\s*(\w+)\s*\(([^)]*)\)")


def parse_signature_arity(signature: str) -> dict[str, int]:
    """Map predicate name -> argument count, from MFOTL signature text.

    Used to reject an event the signature cannot type. Comment lines and
    blanks are skipped; anything else that does not look like a declaration is
    ignored rather than guessed at.
    """
    arity: dict[str, int] = {}
    for line in (signature or "").splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "(*")):
            continue
        match = _SIG_LINE.match(line)
        if not match:
            continue
        name, params = match.group(1), match.group(2).strip()
        arity[name] = len([p for p in params.split(",") if p.strip()]) if params else 0
    return arity


def split_event(event: str) -> tuple[str, int]:
    """Split an MFOTL event into its predicate name and argument count.

    Commas inside a quoted argument do not separate arguments, so the scan
    tracks quotes.
    """
    name, _, rest = event.partition("(")
    args = rest[:-1] if rest.endswith(")") else rest
    if not args:
        return name, 0
    count, in_quotes = 1, False
    for char in args:
        if char == '"':
            in_quotes = not in_quotes
        elif char == "," and not in_quotes:
            count += 1
    return name, count


class MessageMonitor:
    """Checks one agent-to-agent message against the policy before it has effect.

    The enforcer is threaded down unchanged. Both contracts in this project are
    accepted: OpenMaris's ``would_violate(event, ts) -> (bool, str)`` with
    ``add_event``, and the ``check(event, ts) -> result`` / ``record_event``
    shape used by the paper artifact. An object with neither is rejected rather
    than silently allowed.

    Enforcement is serialised: an enforcer that shells out to MonPoly mutates
    shared history, so check-and-record runs under a lock in a worker thread.
    """

    def __init__(self, enforcer: Any, verbose: bool = False):
        self.enforcer = enforcer
        self.verbose = verbose
        self._lock = Lock()
        signature = getattr(enforcer, "signature", None)
        self._arity = parse_signature_arity(signature) if signature else None

    async def check(
        self,
        from_agent: str,
        to_agent: str,
        payload: Any,
        timestamp: Optional[int] = None,
    ) -> tuple[bool, str, Any]:
        """Check one message and, if allowed, record it.

        Returns ``(allowed, reason, payload)``. On a block nothing is recorded.
        """
        if timestamp is None:
            timestamp = int(time.time())
        allowed, reason = await asyncio.to_thread(
            self._check_and_record, from_agent, to_agent, payload, timestamp
        )
        if not allowed and self.verbose:
            print(f"[BLOCKED] {from_agent} -> {to_agent}: {reason}")
        return allowed, reason, payload

    def _check_and_record(
        self, from_agent: str, to_agent: str, payload: Any, timestamp: int
    ) -> tuple[bool, str]:
        with self._lock:
            return self._check_locked(from_agent, to_agent, payload, timestamp)

    async def record_trusted_event(self, event: str, timestamp: int) -> None:
        """Append a typed event from a trusted application control path."""
        await asyncio.to_thread(self._record_trusted_event, event, timestamp)

    def _record_trusted_event(self, event: str, timestamp: int) -> None:
        with self._lock:
            typed, reason = self._typed_by_signature(event)
            if not typed:
                raise ValueError(reason)
            self._record(event, timestamp)

    def _check_locked(
        self, from_agent: str, to_agent: str, payload: Any, timestamp: int
    ) -> tuple[bool, str]:
        events = self._to_events(from_agent, to_agent, payload)
        if not any(not e.startswith(f"{OPAQUE_PREDICATE}(") for e in events):
            # Fail closed. A payload with no message_type yields only the
            # opaque send_info event, which carries the fields as one JSON
            # string, so a field-level policy could never see them.
            return False, NO_EVENT_REASON

        for event in events:
            typed, reason = self._typed_by_signature(event)
            if not typed:
                return False, reason

        for event in events:
            violates, reason = self._decide(event, timestamp)
            if violates:
                return False, reason

        for event in events:
            self._record(event, timestamp)
        return True, ""

    @staticmethod
    def _to_events(from_agent: str, to_agent: str, payload: Any) -> list[str]:
        action = SendInfoAction(
            agent_id=from_agent,
            timestamp=0,  # unused by to_mfotl(); the check carries the timestamp
            to_agent=to_agent,
            info=payload if isinstance(payload, dict) else {},
        )
        return action.to_mfotl()

    def _typed_by_signature(self, event: str) -> tuple[bool, str]:
        """Reject an event the policy signature cannot type.

        The remote peer chooses the payload's fields, so it also chooses the
        predicate name and the argument count. An undefined predicate is worse
        than useless: MonPoly exits on a parse error with no output, which an
        enforcer that reads only stdout takes for "no rule matched", and the
        event is then recorded and replayed on every later check. One such
        message can leave the process enforcing nothing.

        Skipped when the enforcer exposes no signature, there being nothing to
        check against.
        """
        if self._arity is None:
            return True, ""
        name, arity = split_event(event)
        declared = self._arity.get(name)
        if declared is None:
            return False, f"rejected: '{name}' is not in the policy signature"
        if declared != arity:
            return False, (
                f"rejected: {name} takes {declared} arguments in the policy "
                f"signature, this message yields {arity}"
            )
        return True, ""

    def _decide(self, event: str, timestamp: int) -> tuple[bool, str]:
        """Ask the enforcer about one event. Returns ``(violates, reason)``."""
        if hasattr(self.enforcer, "would_violate"):
            violates, reason = self.enforcer.would_violate(event, timestamp)
            return violates is not False, str(reason)
        if hasattr(self.enforcer, "check"):
            result = self.enforcer.check(event, timestamp)
            if getattr(result, "allowed", None) is not True:
                names = ", ".join(getattr(result, "policy_names", None) or [])
                reason = getattr(result, "violation_reason", "") or "blocked by policy"
                return True, f"{names}: {reason}" if names and names not in reason else reason
            return False, ""
        return True, "rejected: enforcer has neither would_violate() nor check()"

    def _record(self, event: str, timestamp: int) -> None:
        recorder = getattr(self.enforcer, "add_event", None) or getattr(
            self.enforcer, "record_event", None
        )
        if recorder is None:
            raise AttributeError(
                "enforcer has neither add_event() nor record_event(), so an "
                "allowed message could not be recorded and later temporal "
                "checks would read an incomplete history"
            )
        recorder(event, timestamp)
