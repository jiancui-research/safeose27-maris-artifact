"""Compatibility imports for the OpenMaris message monitor."""

from ...message_monitor import (
    FROM_FIELD,
    NO_EVENT_REASON,
    OPAQUE_PREDICATE,
    MessageMonitor,
    parse_signature_arity,
    split_event,
)

__all__ = [
    "FROM_FIELD",
    "NO_EVENT_REASON",
    "OPAQUE_PREDICATE",
    "MessageMonitor",
    "parse_signature_arity",
    "split_event",
]
