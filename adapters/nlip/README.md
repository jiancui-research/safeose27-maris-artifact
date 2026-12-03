# NLIP Privacy Policy Adapter

Sender-side privacy policy adapter for structured NLIP messages over HTTP, following [ECMA-430](https://ecma-international.org/publications-and-standards/standards/ecma-430/) and the [ECMA-431 HTTP binding](https://ecma-international.org/publications-and-standards/standards/ecma-431/).

## Quick start

```sh
uv sync --locked
uv run --locked pytest -q
uv run --locked python examples/local.py
```

To install the pinned adapter and shared monitor packages into an existing `uv` project:

```sh
uv add \
  'openmaris @ git+https://github.com/jiancui-research/maris-a2a.git@81cffd1cdd4eb517c589ee2f6f24151936dbd249' \
  'maris-nlip @ git+https://github.com/jiancui-research/maris-nlip.git@c85b6adc33b6b8533d4a4ab307d118a06d58d5ab'
```

## Usage

Create an `NLIPClient` with a configured sender ID, a fixed mapping from recipient IDs to endpoint URLs, a shared `MessageMonitor`, an application schema validator, and an `httpx.AsyncClient`. Call `await client.send(recipient, structured_message(payload))`.

- See [`tests/test_client.py`](tests/test_client.py) for unit tests covering policy decisions and schema validation.
- Use `MonPolyEnforcer` from the [A2A adapter and shared monitor repository](https://github.com/jiancui-research/maris-a2a) for temporal MFOTL policies.
- See the [SafeOSE 2027 evaluation artifact](https://github.com/jiancui-research/safeose27-maris-artifact) for the demo video, runnable clinic boundary check, 360-run multi-agent workflow suite, policies, and archived receipts.

## Security scope

The adapter accepts one structured JSON object in the envelope's primary `content` field and rejects extra envelope keys or optional `submessages`. Applications should define complete payload schemas, reject undeclared fields, bind recipient IDs to fixed HTTPS endpoints (loopback HTTP is supported for local testing), disable redirects, and supply ordered consent and revocation events via `MessageMonitor.record_trusted_event`.

Released under the [MIT License](LICENSE).
