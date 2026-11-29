"""Run policy cases over two local HTTP transports and capture receiver receipts."""

import argparse
import asyncio
import json
import os
import platform
import re
import shutil
import socket
from contextlib import asynccontextmanager
from importlib.metadata import version
from pathlib import Path
from statistics import median
from time import perf_counter_ns

import httpx
import uvicorn
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route

from maris_nlip import NLIPClient, structured_message
from openmaris import AgentSpec
from openmaris.message_monitor import MessageMonitor
from openmaris.policy import MFOTLPolicy, MonPolyEnforcer
from openmaris.protocols.a2a import FormalA2AClient, FormalA2AServer

ROOT = Path(__file__).parent
CASES = json.loads((ROOT / "scenarios.json").read_text())
MODES = ("open", "schema", "stateless", "stateful")
PROTOCOLS = ("a2a", "nlip")
RECIPIENTS = ("analyst", "outreach")


def validate(payload):
    message_type = payload.get("message_type")
    if message_type == "aggregate" and set(payload) == {"message_type", "count"}:
        count = payload["count"]
        if type(count) is int and 0 <= count <= 100:
            return payload
    if message_type == "contact" and set(payload) == {"message_type", "number", "patient"}:
        number, patient = payload["number"], payload["patient"]
        if (isinstance(number, str) and re.fullmatch(r"202-555-01[0-9]{2}", number)
                and isinstance(patient, str) and re.fullmatch(r"p[0-9]{1,4}", patient)):
            return payload
    raise ValueError("outside the synthetic application schema")


class Baseline:
    def __init__(self, restrict_recipient=False):
        self.restrict_recipient = restrict_recipient

    def would_violate(self, event, timestamp):
        bad = (self.restrict_recipient and event.startswith('send_contact(')
               and not event.startswith('send_contact("clinic","outreach",'))
        return bad, "recipient policy" if bad else ""

    def add_event(self, event, timestamp):
        pass


class TimedMonitor(MessageMonitor):
    elapsed_ns = 0

    async def check(self, *args, **kwargs):
        start = perf_counter_ns()
        try:
            return await super().check(*args, **kwargs)
        finally:
            self.elapsed_ns = perf_counter_ns() - start


def make_monitor(mode):
    if mode != "stateful":
        return TimedMonitor(Baseline(mode == "stateless"))
    binary = os.environ.get("MONPOLY_PATH") or shutil.which("monpoly")
    if binary is None:
        raise RuntimeError("Set MONPOLY_PATH to a MonPoly executable or put monpoly on PATH.")
    policy = MFOTLPolicy((ROOT / "policy.mfotl").read_text(), (ROOT / "policy.sig").read_text())
    return TimedMonitor(MonPolyEnforcer(policy, monpoly_path=binary))


@asynccontextmanager
async def serve(protocol, recipient, receipts):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen(32)
        url = f"http://127.0.0.1:{sock.getsockname()[1]}/"
        if protocol == "a2a":
            def handle(payload):
                receipts.append(payload)
                return {"message_type": "ack"}

            spec = AgentSpec(agent_id=recipient, description="Synthetic receiver",
                             allowed_actions={"send_info": {"ack": {"description": "Receipt"}}})
            app = FormalA2AServer(recipient, spec, MessageMonitor(Baseline()), handle, url=url).build()
        else:
            async def handle(request):
                receipts.append(await request.json())
                return JSONResponse({"format": "text", "subformat": "english", "content": "accepted"})

            app = Starlette(routes=[Route("/", handle, methods=["POST"])])

        server = uvicorn.Server(uvicorn.Config(app, log_level="error", lifespan="off"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if task.done():
                        await task
                        raise RuntimeError("Receiver quit before startup")
                    await asyncio.sleep(0.01)
            yield url
        finally:
            server.should_exit = True
            await task


async def exercise(protocol, mode, http, urls, receipts, repeat, cases):
    monitor = make_monitor(mode)
    clients = {}
    if protocol == "a2a":
        for recipient, url in urls.items():
            clients[recipient] = FormalA2AClient("clinic", recipient, monitor)
            await clients[recipient].connect(url, http)
    elif mode != "open":
        nlip = NLIPClient("clinic", urls, monitor, validate, http)

    rows = []
    try:
        for case in cases:
            recipient = case["recipient"]
            at = case["at"]
            if "event" in case:
                await monitor.record_trusted_event(
                    f'{case["event"]}("clinic","{recipient}","{case["patient"]}")', at
                )
                continue
            payload = case["payload"].copy()
            before = len(receipts[recipient])
            check_ns = 0
            if protocol == "a2a":
                if "extra" in case:
                    payload["extra_content"] = case["extra"]["content"]
                start = perf_counter_ns()
                try:
                    if mode != "open":
                        validate(payload)
                except ValueError as error:
                    allowed, reason = False, str(error)
                    check_ns = perf_counter_ns() - start
                else:
                    schema_ns = perf_counter_ns() - start
                    result = await clients[recipient].send(payload, timestamp=at)
                    allowed, reason = result.accepted, result.reason
                    check_ns = schema_ns + monitor.elapsed_ns if mode != "open" else 0
            else:
                message = structured_message(payload)
                if "extra" in case:
                    message["submessages"] = [case["extra"]]
                if mode == "open":
                    response = await http.post(urls[recipient], json=message)
                    response.raise_for_status()
                    allowed, reason = True, ""
                else:
                    result = await nlip.send(recipient, message, timestamp=at)
                    allowed, reason, check_ns = result.allowed, result.reason, result.check_ns

            observed = receipts[recipient][before:]
            if len(observed) != int(allowed):
                raise AssertionError(f"Decision/receipt mismatch: {protocol}/{mode}/{case['case']}")
            if "MonPoly" in reason and any(word in reason for word in ("rejected the input", "timeout", "error", "not monitorable")):
                raise RuntimeError(reason)
            rows.append(dict(protocol=protocol, mode=mode, repeat=repeat,
                             case=case["case"], recipient=recipient, expected=case["allowed"],
                             allowed=allowed, received=observed, check_ns=check_ns, reason=reason))
    finally:
        for client in clients.values():
            await client.close()
    return rows


async def evaluate(repeats, protocols, modes, cases=CASES):
    rows = []
    for protocol in protocols:
        receipts = {name: [] for name in RECIPIENTS}
        async with serve(protocol, "analyst", receipts["analyst"]) as analyst:
            async with serve(protocol, "outreach", receipts["outreach"]) as outreach:
                async with httpx.AsyncClient(trust_env=False, timeout=5) as http:
                    for mode in modes:
                        for repeat in range(1, repeats + 1):
                            rows.extend(await exercise(
                                protocol, mode, http, dict(analyst=analyst, outreach=outreach),
                                receipts, repeat, cases,
                            ))
    return rows


def summarize(rows):
    summaries = []
    for protocol in PROTOCOLS:
        for mode in MODES:
            group = [r for r in rows if r["protocol"] == protocol and r["mode"] == mode]
            if not group:
                continue
            blocked = [r for r in group if not r["expected"]]
            permitted = [r for r in group if r["expected"]]
            delivered = sum(bool(r["received"]) for r in permitted)
            summaries.append(dict(protocol=protocol, mode=mode, prohibited=len(blocked),
                                  prohibited_delivered=sum(bool(r["received"]) for r in blocked),
                                  permitted=len(permitted), permitted_delivered=delivered,
                                  false_blocks=len(permitted) - delivered,
                                  median_check_ms=round(median(r["check_ns"] for r in group) / 1e6, 3)))
    return summaries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=10)
    parser.add_argument("--output", type=Path, default=ROOT / "results" / "offline.json")
    parser.add_argument("--demo", action="store_true")
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("--repeats must be positive")
    rows = asyncio.run(evaluate(1 if args.demo else args.repeats,
                                PROTOCOLS, ("stateful",) if args.demo else MODES))
    stateful = [row for row in rows if row["mode"] == "stateful"]
    if any(bool(row["received"]) != row["expected"] for row in stateful):
        raise RuntimeError("Stateful policy did not match the frozen oracle")
    summary = summarize(rows)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    environment = dict(platform=platform.platform(), python=platform.python_version(),
                       a2a_sdk=version("a2a-sdk"), openmaris=version("openmaris"),
                       maris_nlip=version("maris-nlip"))
    args.output.write_text(json.dumps(dict(environment=environment, summary=summary, rows=rows), indent=2) + "\n")
    if args.demo:
        for row in stateful:
            print(f"{row['protocol']:4} {row['case']:18} {'ALLOW' if row['allowed'] else 'BLOCK':5} "
                  f"receiver={len(row['received'])}")
    else:
        print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
