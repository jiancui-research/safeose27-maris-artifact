import asyncio

import httpx
import pytest
from openmaris.message_monitor import MessageMonitor

from maris_nlip import NLIPClient, structured_message


class RejectContacts:
    def would_violate(self, event, timestamp):
        return event.startswith("send_contact("), "restricted contact"

    def add_event(self, event, timestamp):
        pass


def test_only_allowed_checked_content_reaches_transport():
    async def run():
        bodies = []

        def receiver(request):
            bodies.append(request.content)
            return httpx.Response(200)

        def validate(payload):
            if set(payload) != {"message_type", "value"}:
                raise ValueError("unknown content fields")
            return payload

        async with httpx.AsyncClient(transport=httpx.MockTransport(receiver)) as http:
            client = NLIPClient("clinic", {"peer": "https://peer.example/"},
                                MessageMonitor(RejectContacts()), validate, http)
            allowed = structured_message({"message_type": "aggregate", "value": 12})
            blocked = structured_message({"message_type": "contact", "value": "555-0100"})
            assert (await client.send("peer", allowed)).allowed
            assert not (await client.send("peer", blocked)).allowed
            assert not (await client.send("peer", {**allowed, "submessages": [blocked]})).allowed
            assert not (await client.send("other", allowed)).allowed
            assert len(bodies) == 1
            assert b'aggregate' in bodies[0]
            assert b'555-0100' not in bodies[0]

    asyncio.run(run())


def test_endpoints_reject_cleartext_outside_loopback():
    with pytest.raises(ValueError, match="fixed HTTPS"):
        NLIPClient("clinic", {"peer": "http://peer.example/"},
                   MessageMonitor(RejectContacts()), dict, None)
