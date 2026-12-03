# A2A Protocol Adapter and Shared Policy Monitor

Python implementation of the A2A protocol adapter (`a2a-sdk` client and server wrappers) and the shared MFOTL/MonPoly policy monitor used by both the A2A and NLIP adapters.

## Key modules

- [`openmaris/protocols/a2a/client.py`](openmaris/protocols/a2a/client.py): `FormalA2AClient` intercepts outgoing A2A messages before network dispatch and attaches the adapter-bound `"from"` identity only on a permit.
- [`openmaris/protocols/a2a/server.py`](openmaris/protocols/a2a/server.py): `FormalA2AServer` and `FormalAgentExecutor` mediate inbound A2A requests and outgoing agent replies before enqueueing them.
- [`openmaris/protocols/a2a/agent_card.py`](openmaris/protocols/a2a/agent_card.py): Generates A2A `AgentCard` skill declarations from declared message types.
- [`openmaris/message_monitor.py`](openmaris/message_monitor.py): Shared `MessageMonitor` that maps validated payloads to typed MFOTL events, validates predicate names and arities against the policy signature (fail-closed), and serializes MonPoly check-and-record calls under a lock released before network dispatch.
- [`openmaris/policy/enforcer.py`](openmaris/policy/enforcer.py) and [`openmaris/policy/mfotl.py`](openmaris/policy/mfotl.py): `MFOTLPolicy` and `MonPolyEnforcer` interface to MonPoly.

Released under the [MIT License](LICENSE).
