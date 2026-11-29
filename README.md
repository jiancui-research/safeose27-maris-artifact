# Maris at the A2A and NLIP sender boundary

Reproduction package for SafeOSE 2027 AI Security Hackathon Area 03. It runs
the same synthetic disclosure decisions over two loopback HTTP transports.
The receiving services record the messages they actually observe.

- [Maris for A2A](https://github.com/jiancui-research/maris-a2a) preserves the
  original OpenMaris integration and history.
- [Maris for NLIP](https://github.com/jiancui-research/maris-nlip) installs a
  sender-side adapter for structured NLIP over HTTP.
- `pyproject.toml` and `uv.lock` name the precise revisions and dependencies.

## Run locally

Install [uv](https://docs.astral.sh/uv/) and Python 3.12. Live stateful runs need
[MonPoly](https://bitbucket.org/jshs/monpoly) at commit
`78b74d6c6f427ca391a1aa8d54d3a680abb30fd7`. With an OCaml 4.14 opam switch:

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

The demo prints `receiver=1` for delivered actions and `receiver=0` for
denials. In both protocols the identical synthetic contact succeeds after a
grant and fails after revocation. Results are written under `results/`.

No MonPoly or model login is needed to verify the archived receiver receipts:

```sh
uv run --locked python verify_evidence.py evidence/offline.json
```

## Run in Docker

The container installs MonPoly and the locked Python packages from public
sources. After the image builds, the demo and full evaluation use only local
HTTP and run with Docker's network disabled:

```sh
docker build -t safeose-maris .
docker run --rm --network none safeose-maris
docker run --rm --network none safeose-maris sh -c '
  uv run --locked python verify_evidence.py evidence/offline.json &&
  uv run --locked python evaluate.py --repeats 10 &&
  uv run --locked python verify_evidence.py results/offline.json
'
```

The full run writes a fresh result inside the container. To retain it, run
the commands with a named container and copy out
`/home/opam/artifact/results/offline.json` before removing that container.

## Evaluation

[`scenarios.json`](scenarios.json) fixes seven proposed sends and their expected
policy decisions. Grant and revoke fixtures enter through a trusted local
control path at ordered logical timestamps. The two transport adapters use the
same application fields and stateful OpenMaris/MonPoly policy. The open,
schema-only, and stateless conditions remove progressively different
checks. History is reset per condition and repetition. Each receiver is a
different loopback HTTP endpoint with a configured identity. The transport
contrast uses an undeclared JSON field in A2A and an extra text submessage in
NLIP. Both carry the same synthetic contact in an unsupported content path.

Archived JSON gives sender decisions and receiver payloads. It reports forbidden
deliveries, permitted deliveries, false blocks, and median sender validation
time. NLIP timing includes request construction. Network round trips and receiver
checks are excluded. Wall-clock timings vary across machines.

## Optional model-generated proposals

`uv run --locked python model_runs.py` uses a separately logged-in ChatGPT
subscription via Codex CLI. It sends only synthetic input in an ephemeral
read-only workspace. It records one first attempt per case. Each saved
proposal can be replayed over both local transports. Archive an attempt
directory before retrying with a new directory. Login or CLI setup failures are
recorded in `preflight.jsonl` without sending a model request. Run the same
command after restoring ChatGPT login or quota to resume cases with no saved
attempt. See `--help` for flags.

Replay the three archived proposals with the same local stateful policy:

```sh
uv run --locked python model_runs.py --replay --directory evidence/model
```

## Report and demo materials

The [release](https://github.com/jiancui-research/safeose27-maris-artifact/releases/tag/safeose27-v2)
contains the seven-page report, editable PowerPoint figures and the 3:45 silent reference cut. Follow
[the author script](demo/pitch.md) to make the author-presented recording.
The cut uses the actual adapter source and recorded receiver evidence.

## Scope and license

The demo assumes trusted endpoint configuration, ordered authorization inputs,
and protected outbound transport. The NLIP adapter accepts one structured JSON
message and denies unknown fields and additional submessages. The evaluation
covers synthetic workflows, one process-local history, and the monitored path.

MIT. The formal policy engine and A2A transport are from OpenMaris. The NLIP
adapter follows [ECMA-430](https://ecma-international.org/publications-and-standards/standards/ecma-430/)
and the [ECMA-431 HTTP binding](https://ecma-international.org/publications-and-standards/standards/ecma-431/).
