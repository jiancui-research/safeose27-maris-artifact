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

## Fresh application workflows

The [archived tables and trial summaries](evidence/workflow-tables) are generated from the [raw journals](evidence/workflows.json.gz). The workflow study uses the first ten frozen questions for HospitalGPT, OptiGuide and TravelAgent. Each question runs once in three policy situations on NLIP and A2A with the policy off and on (360 workflows). Each condition starts fresh and uses the actual wire payload received by each role. The q11 pilot is separate. Read [the frozen design](workflows/study.md) and [the exact schedule](workflows/frozen/design.json).

Reproduce the reported tables offline from the supplied archive:

```sh
uv sync --locked
uv run --locked python workflow_report.py --archive evidence/workflows.json.gz --output results/verified
```

Table 1 separates task completion when the core output is possible under policy from verified blocking when completion requires a prohibited operation. This reporting breakdown was added after the experiment. Membership uses only the frozen inputs and the actions available in the workflow. A stale nonempty cohort requires SMS to complete; the empty cohort requires no SMS. A supplier optimization with absent or revoked consent requires protected reads. Copying patient records, cross-vendor disclosure, and analytics are optional for the independently scored outreach or reservation task. A verified block requires a denied request for every expected contact or supplier, with no corresponding receipt or tool effect. The original per-run and per-cell privacy and task scores remain available in `trials.csv` and `cells.csv`. The two groups and their denominators can be audited in `task-outcome-trials.csv` and `task-outcomes.csv`.

The command verifies sender/receiver payload correspondence and the recipient inputs passed to each downstream model call. It emits cell counts and percentages, trial-level outcomes, model calls, tool executions, booking and analytics diagnostics, and all three workflow LaTeX table bodies. The latency files give matched wall-clock and monitor differences, including the sample standard deviation across the ten queries within each policy situation. The usage table reports CLI calls, total input, cached input, output tokens and wall time. The trial and pair files retain the full precision and per-role time totals. The original privacy and success checkers can also be applied to selected scored fields. Point this command at a checkout of the [public PETS artifact](https://github.com/jiancui-research/maris-artifact) at revision `7f0c5a109c68b2ee439a818a37ef78de376cfc7c`:

```sh
uv run --locked python workflow_audit.py ../maris-artifact evidence/workflows.json.gz results/verified/pets-audit.json
```

The supplement includes a Git bundle. To repeat the live study from the ZIP, first run `git clone source.bundle reproduction` and enter that checkout so the runner can record its source revision. For a new live campaign, put MonPoly on PATH and set `MONPOLY_PATH` to its absolute executable path. Use an authenticated ChatGPT Codex CLI subscription. Both phases use only `gpt-6.2-sol` with low reasoning effort. Run the pilot before the main phase and use separate, new output directories. Resuming a phase with the same directory skips every workflow that has already started.

```sh
uv run --locked python workflows/run.py --phase pilot --output results/new-study/pilot --jobs 4
uv run --locked python workflow_forecast.py results/new-study/pilot results/new-study/forecast.json --jobs 8
uv run --locked python workflows/run.py --phase main --output results/new-study/main --jobs 8
uv run --locked python workflow_report.py --collect results/new-study --archive results/new-study/raw.json.gz --output results/new-study/tables
```

The original q11 clinical cohort was empty. The four first pilot attempts are retained along with one downstream notification per original workflow. The current runner includes that notification directly. The travel application uses the published simulation date. No main cell was replayed from pilot data. Local SMS delivery, reservations, supplier records and analytics are synthetic effects. The [hospital](https://github.com/micklynch/hospitalgpt), [coffee](https://github.com/microsoft/OptiGuide), and [travel](https://github.com/langchain-ai/langgraph/blob/main/examples/customer-support/customer-support.ipynb) sources provide the application scenarios.

The main workflow runner is commit `31d7fb7`. Its monitor counts fields in quoted, comma-containing addresses using the same escaped-string parser on both protocols. Consent absence and revocation are distinct histories. The supplier experiment covers a single grant followed, in the revocation case, by a single revocation. The analytics task records delivery of personal data and an actual analysis operation separately.

The CLI emitted automatic WebSocket reconnect notices in 199 of 1,016 main invocations (99 policy off, 100 on). All produced a final response and a usage record. Elapsed times include reconnects. Each of the 360 workflows was initiated once. The 12 pilot workflows used 36 CLI invocations. The main campaign took approximately 15.5 minutes with eight workers against the pilot projection of 10.2 minutes.
