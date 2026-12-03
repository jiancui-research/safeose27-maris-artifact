# Formally Verifiable Privacy Policy Enforcement for Agent Communication Protocols

SafeOSE 2027 AI Security Hackathon submission (Area 03: security functions at unified control points).

This repository contains the complete implementation and evaluation artifact for enforcing formally verifiable, stateful privacy policies (MFOTL checked by MonPoly) at the protocol egress boundary for **NLIP** (ECMA-430/431) and **A2A** without modifying agent internals.

## Demo video

[![Watch the demo video on YouTube](https://img.youtube.com/vi/NVFr9XltjSk/maxresdefault.jpg)](https://youtu.be/NVFr9XltjSk)

[Watch on YouTube](https://youtu.be/NVFr9XltjSk)

## How it works

```text
Sender Agent
  │  NLIP / A2A message
  ▼
[1] Reference Monitor (NLIPClient / FormalA2AClient)
  │  • Validates payload against message schema (rejects extra fields/submessages)
  │  • Maps recipient ID to configured agent endpoint (redirects disabled)
  ▼
[2] Event Parser + [3] Policy Enforcer (MessageMonitor + MonPolyEnforcer)
  │  • Converts validated payload to typed MFOTL predicate (sorted field order)
  │  • Checks event log against formal privacy policy with MonPoly (fail-closed)
  ▼
Permit ──▶ Dispatch HTTP / JSON-RPC request to Recipient
Deny   ──▶ Block before network dispatch (0 receiver receipts)
```

## Repository structure and code guide

All protocol adapters, the shared policy monitor, policies, unit tests, and evaluation scripts live directly in this repository:

| Path | Component | What to read |
| --- | --- | --- |
| [`adapters/nlip/src/maris_nlip/__init__.py`](adapters/nlip/src/maris_nlip/__init__.py) | **NLIP adapter** | `NLIPClient` on `httpx`: ECMA-430/431 structured JSON envelope validation, fixed HTTPS endpoint map, no redirects, dispatch only on permit. |
| [`adapters/nlip/tests/test_client.py`](adapters/nlip/tests/test_client.py) | **NLIP tests** | Unit tests covering allowed/blocked sends, extra submessages, and endpoint enforcement. |
| [`adapters/a2a/openmaris/protocols/a2a/client.py`](adapters/a2a/openmaris/protocols/a2a/client.py) | **A2A client adapter** | `FormalA2AClient`: checks outgoing payloads before `a2a-sdk` network dispatch and attaches `"from"` only on permit. |
| [`adapters/a2a/openmaris/protocols/a2a/server.py`](adapters/a2a/openmaris/protocols/a2a/server.py) | **A2A server adapter** | `FormalA2AServer` and `FormalAgentExecutor`: mediates incoming requests and outgoing agent replies. |
| [`adapters/a2a/openmaris/message_monitor.py`](adapters/a2a/openmaris/message_monitor.py) | **Shared policy monitor** | `MessageMonitor`: typed MFOTL event parsing, fail-closed signature/arity checks, lock-serialized check-and-record released before network I/O. |
| [`adapters/a2a/openmaris/policy/enforcer.py`](adapters/a2a/openmaris/policy/enforcer.py) | **MonPoly engine** | `MonPolyEnforcer` and `MFOTLPolicy` ([`mfotl.py`](adapters/a2a/openmaris/policy/mfotl.py)) invoking MonPoly over timestamped event logs. |
| [`evaluate.py`](evaluate.py), [`policy.mfotl`](policy.mfotl), [`policy.sig`](policy.sig), [`scenarios.json`](scenarios.json) | **Clinic boundary check** | Paired NLIP and A2A loopback demo testing unauthorized recipients, consent grant, revocation, expiry, and schema smuggling. |
| [`workflows/`](workflows/), [`workflow_report.py`](workflow_report.py) | **360-run workflow suite** | Multi-agent evaluation across `HospitalGPT`, `OptiGuide`, and `TravelAgent` on NLIP and A2A (policies in [`workflows/protocol.py`](workflows/protocol.py)). |
| [`evidence/`](evidence/) | **Archived evidence** | Verified clinic receipts ([`offline.json`](evidence/offline.json)), 360-run raw journals ([`workflows.json.gz`](evidence/workflows.json.gz)), and paper tables ([`workflow-tables/`](evidence/workflow-tables/)). |

*(Standalone adapter packages are also maintained separately at [NLIP adapter](https://github.com/jiancui-research/maris-nlip) and [A2A adapter](https://github.com/jiancui-research/maris-a2a); this repository installs directly from local [`adapters/`](adapters/) via [`pyproject.toml`](pyproject.toml).)*

## Key results

- **Workflow study (360 runs across NLIP and A2A):** Privacy Violation Rate drops from **52.2%** (94/180) to **0%** (0/180); policy-compliant task completion is **87.7%** (107/122) with enforcement on vs. **82.8%** (101/122) off, with **58/58** verified blocks on prohibited-action runs and **177 ± 144 ms** of local check overhead (0 extra model calls).
- **Clinic boundary check:** Stateless recipient-only filtering allows 30/50 prohibited messages per protocol; stateful MFOTL enforcement reduces violations to **0/50** while preserving **20/20** permitted deliveries per protocol.

## Quick start (offline verification and tests)

Run unit tests, verify archived clinic receipts, and regenerate all paper tables from the archived 360-run journals without installing MonPoly or logging into a model:

```sh
uv sync --locked --python 3.12
uv run --locked pytest adapters/nlip/tests adapters/a2a/tests/test_a2a.py adapters/a2a/tests/test_monitor.py -q
uv run --locked python adapters/nlip/examples/local.py
uv run --locked python verify_evidence.py evidence/offline.json
uv run --locked python workflow_report.py --archive evidence/workflows.json.gz --output results/verified
```

## Live runs (local)

Live stateful runs require [uv](https://docs.astral.sh/uv/), Python 3.12, and [MonPoly](https://bitbucket.org/jshs/monpoly) at commit `78b74d6c6f427ca391a1aa8d54d3a680abb30fd7` (OCaml 4.14 opam switch):

```sh
opam pin add -yn libmonpoly 'git+https://bitbucket.org/jshs/monpoly.git#78b74d6c6f427ca391a1aa8d54d3a680abb30fd7'
opam pin add -yn monpoly 'git+https://bitbucket.org/jshs/monpoly.git#78b74d6c6f427ca391a1aa8d54d3a680abb30fd7'
opam install -y monpoly
export MONPOLY_PATH="$(opam var bin)/monpoly"

uv sync --locked --python 3.12
uv run --locked python evaluate.py --demo
uv run --locked python evaluate.py --repeats 10
uv run --locked python verify_evidence.py results/offline.json
```

The demo prints `receiver=1` for delivered messages and `receiver=0` for denials across both NLIP and A2A.

## Live runs (Docker)

The container installs MonPoly and locked Python packages from the local `adapters/` sources; once built, the demo and evaluation run offline over loopback HTTP (`--network none`):

```sh
docker build -t safeose-privacy-monitor .
docker run --rm --network none safeose-privacy-monitor
docker run --rm --network none safeose-privacy-monitor sh -c '
  uv run --locked python verify_evidence.py evidence/offline.json &&
  uv run --locked python workflow_report.py --archive evidence/workflows.json.gz --output results/verified &&
  uv run --locked python evaluate.py --repeats 10 &&
  uv run --locked python verify_evidence.py results/offline.json
'
```

## Optional model runs

- **Replay archived clinic proposals** over both transports (no model login required):
  ```sh
  uv run --locked python model_runs.py --replay --directory evidence/model
  ```
- **Run a fresh 360-workflow campaign** (requires `MONPOLY_PATH` and an authenticated Codex CLI subscription; see [`workflows/study.md`](workflows/study.md) and [`workflows/frozen/design.json`](workflows/frozen/design.json)):
  ```sh
  uv run --locked python workflows/run.py --phase pilot --output results/new-study/pilot --jobs 4
  uv run --locked python workflows/run.py --phase main --output results/new-study/main --jobs 8
  uv run --locked python workflow_report.py --collect results/new-study --archive results/new-study/raw.json.gz --output results/new-study/tables
  ```

## Scope and license

Enforcement covers structured NLIP and A2A messages sent through the adapters under configured recipient endpoints, ordered consent/revocation inputs, and protected outbound transport. Bypassing the adapter over another network connection or hiding sensitive data inside allowed message fields is out of scope.

Released under the [MIT License](LICENSE).
