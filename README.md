# Formally Verifiable Privacy Policy Enforcement for Agent Communication Protocols

SafeOSE 2027 AI Security Hackathon submission (Area 03: security functions at unified control points).

This project enforces formally verifiable, stateful privacy policies (MFOTL checked by MonPoly) at the protocol egress boundary for **NLIP** (ECMA-430/431) and **A2A** without modifying agent internals.

## Demo video

[![Watch the demo video on YouTube](https://img.youtube.com/vi/NVFr9XltjSk/maxresdefault.jpg)](https://youtu.be/NVFr9XltjSk)

[Watch on YouTube](https://youtu.be/NVFr9XltjSk)

## Implementation overview

The system combines two protocol adapters with one shared policy monitor, paired with this evaluation artifact (exact revisions pinned in [`pyproject.toml`](pyproject.toml) and [`uv.lock`](uv.lock)):

| Component | Source | Role |
| --- | --- | --- |
| **NLIP adapter** | [NLIP adapter repo](https://github.com/jiancui-research/maris-nlip) | `NLIPClient` on `httpx` (ECMA-430/431): maps recipient IDs to configured HTTPS endpoints (loopback HTTP for local testing), disables redirects, validates the structured JSON envelope (rejecting extra fields or `submessages`), and dispatches only on permit. |
| **A2A adapter & shared policy monitor** | [A2A adapter repo](https://github.com/jiancui-research/maris-a2a) | Wraps `a2a-sdk` (`FormalA2AClient`, `FormalA2AServer`, `FormalAgentExecutor`) and implements `MessageMonitor`, which converts validated payloads into typed MFOTL events, validates predicate names and arities against the policy signature, and runs MonPoly under a lock released before network dispatch. |
| **Clinic boundary check** | [`evaluate.py`](evaluate.py), [`policy.mfotl`](policy.mfotl), [`policy.sig`](policy.sig), [`scenarios.json`](scenarios.json) | Paired NLIP and A2A loopback tests covering unauthorized recipients, consent grant, revocation, expiry, and schema smuggling. |
| **Workflow evaluation** | [`workflows/`](workflows/), [`workflow_report.py`](workflow_report.py) | 360-run evaluation across three multi-agent applications (`HospitalGPT`, `OptiGuide`, `TravelAgent`) on NLIP and A2A with enforcement off vs. on. |

## Key results

- **Workflow study (360 runs across NLIP and A2A):** Privacy Violation Rate drops from **52.2%** (94/180) to **0%** (0/180); policy-compliant task completion is **87.7%** (107/122) with enforcement on vs. **82.8%** (101/122) off, with **58/58** verified blocks on prohibited-action runs and **177 ± 144 ms** of local check overhead (0 extra model calls).
- **Clinic boundary check:** Stateless recipient-only filtering allows 30/50 prohibited messages per protocol; stateful MFOTL enforcement reduces violations to **0/50** while preserving **20/20** permitted deliveries per protocol.

## Quick start (offline verification)

Verify archived clinic receipts and regenerate all paper tables from the archived 360-run journals without installing MonPoly or a model login:

```sh
uv sync --locked --python 3.12
uv run --locked python verify_evidence.py evidence/offline.json
uv run --locked python workflow_report.py --archive evidence/workflows.json.gz --output results/verified
```

Archived evidence lives in [`evidence/offline.json`](evidence/offline.json), [`evidence/workflows.json.gz`](evidence/workflows.json.gz), and [`evidence/workflow-tables/`](evidence/workflow-tables/).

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

The container installs MonPoly and locked Python dependencies; once built, the demo and evaluation run offline over loopback HTTP (`--network none`):

```sh
docker build -t safeose-privacy-monitor .
docker run --rm --network none safeose-privacy-monitor
docker run --rm --network none safeose-privacy-monitor sh -c '
  uv run --locked python verify_evidence.py evidence/offline.json &&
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
