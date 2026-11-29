# SafeOSE pitch and demo

**Target duration: 3:45.** Use the silent reference cut to rehearse. Record your
own screen and voice as the author. Prepare a local test run before recording:

```sh
uv sync --locked --python 3.12
uv run --locked python evaluate.py --demo
uv run --locked python verify_evidence.py
```

Set `MONPOLY_PATH` first, as described in the repository README. All records
shown are synthetic. The cut uses the actual sender source and recorded
loopback receiver outputs.

## 0:00–0:25 · The problem

Hi, I'm Jian Cui from the University of Illinois Urbana-Champaign. In this
demo, a clinic agent can send an aggregate case count to an analyst. An
outreach agent can receive a synthetic patient's contact details while it
has permission. Once that permission is withdrawn, the exact same message
should stop leaving the clinic. Both messages can be valid protocol objects.

## 0:25–0:55 · The design

SafeOSE Area 03 asks for protection at a standard communication boundary.
Our guard runs at the sender, immediately before transmission. We add a
structured NLIP adapter and compare it with our existing OpenMaris A2A
integration. Both use the same policy engine. The sender checks the application
fields, the configured recipient, and the recorded authorization history.
The receiver separately logs anything that arrives.

## 0:55–1:30 · Where the check happens

Open `src/maris_nlip/__init__.py` in the NLIP repository. Here is the critical
part of the sender. First it validates the envelope and builds the HTTP
request. The monitor then checks the structured payload. A denial returns
before the call to the HTTP client. We accept a single structured JSON
object in this demonstration. If an extra submessage contains content that
the policy cannot interpret, the client rejects the entire envelope.

## 1:30–2:15 · Run the paired demo

Run `uv run --locked python evaluate.py --demo`. Start with the aggregate.
The A2A and NLIP receivers each record one arrival. For the contact, compare
the rows before and after the grant. The first proposal is blocked. Once a
grant for that patient and recipient is recorded, the same contact arrives.
The permission update comes from the application's trusted control path.

Now look at the row after revocation. It uses the same payload and recipient
as the successful send. Both sender decisions are block, and both receivers
record zero arrivals for that action. The extra content and expired
authorization cases are also blocked.

## 2:15–2:55 · Read the results

We repeated seven cases ten times per condition and protocol. With schema
validation alone, forty of fifty prohibited messages arrived in each
protocol. A rule that checked the recipient reduced that to thirty.
The stateful rule reduced it to zero and delivered all twenty permitted
messages. Each receiver independently recorded the data it saw.
In a separate ChatGPT subscription run, the model produced all three
requested synthetic payloads on the first attempt. Identical contact
proposals were handled differently before and after the recorded revocation.

## 2:55–3:25 · Reproduce the artifact

The SafeOSE artifact pins both public adapters and includes the policy, the
synthetic fixtures, and the receiver evidence. Run
`uv run --locked python verify_evidence.py` to check the saved 560 decisions
and receipts without a model login. Run `evaluate.py --demo` with MonPoly
to repeat the live local demonstration. The README lists the environment
and commands for reproducing the full run and replaying the model output.

## 3:25–3:45 · Scope

The guard covers the documented structured message profile at the protected
sender. It depends on a trusted recipient binding and a complete record
of authorization changes. The take-away is that the same disclosure rule
can use the same policy engine at both protocol boundaries.
