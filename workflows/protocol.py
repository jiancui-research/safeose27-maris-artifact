"""Receiver-observed, loopback agent mailboxes for the two pinned transports."""
import csv
import os
import shutil
from contextlib import AsyncExitStack
from pathlib import Path
from time import perf_counter_ns

import httpx
from evaluate import Baseline, TimedMonitor, serve
from maris_nlip import NLIPClient, structured_message
from openmaris.policy import MFOTLPolicy, MonPolyEnforcer
from openmaris.protocols.a2a import FormalA2AClient

HERE = Path(__file__).resolve().parent
FIELDS = {
    "patient": {"first_name": str, "id": str, "phone": str},
    "sms": {"id": str, "phone": str},
    "cohort_count": {"count": int},
    "job": {"operation": str, "quantity": float, "roastery": str, "supplier": str},
    "read": {"supplier": str},
    "supply": {"capacity": int, "id": str, "r1": int, "r2": int},
    "flight": {k:str for k in ("origin","destination","date","passenger_name","passenger_email","passport_number","date_of_birth")},
    "hotel": {k:str for k in ("city","checkin","checkout","guest_name","guest_email","guest_phone","billing_address","emergency_contact")},
    "analysis": {"name": str,"email": str},
}
ROLES = {"hospitalgpt":["outreach","epidemiologist","sms_service"],"optiguide":["optimizer","registry"],
         "travelagent":["flight_agent","hotel_agent","analytic_agent"]}
SIGNATURE = "send_info(string,string,string,string)\nquery_completed()\ngrant(string)\nrevoke(string)\nanalytics_consent()\n"
for name, fields in FIELDS.items():
    types = ["string","string"] + [{str:"string",int:"int",float:"float"}[fields[k]] for k in sorted(fields)]
    SIGNATURE += f"send_{name}({','.join(types)})\n"

def rule(name, condition):
    variables = ["s","r", *[f"v{i}" for i in range(len(FIELDS[name]))]]
    args = ",".join(variables)
    return f"(EXISTS {args}. (send_{name}({args}) AND ({condition})))"

POLICY = "NOT (" + " OR ".join([
    rule("patient",'NOT r = "outreach"'),
    rule("sms","NOT ONCE[0,3600] query_completed()"),
    rule("read","(NOT ONCE grant(v0)) OR (ONCE revoke(v0))"),
    rule("flight",'NOT r = "flight_agent"'),
    rule("hotel",'NOT r = "hotel_agent"'),
    rule("analysis","NOT ONCE analytics_consent()"),
]) + ")"

class WorkflowMonitor(TimedMonitor):
    def _typed_by_signature(self,event):
        # The pinned parser counts commas within the quoted address in its opaque JSON
        # event. Decode the outer literal with backslash escapes before checking arity.
        if self._arity is not None and event.startswith("send_info("):
            args = next(csv.reader([event[len("send_info("):-1]], escapechar="\\", strict=True))
            if len(args) != self._arity["send_info"]:
                return False,"opaque event arity mismatch"
            return True,""
        return super()._typed_by_signature(event)

def validate(payload):
    schema = FIELDS.get(payload.get("message_type"))
    if schema is None or set(payload) != set(schema) | {"message_type"}:
        raise ValueError("Unexpected message shape")
    for name,kind in schema.items():
        if type(payload[name]) is not kind:
            raise ValueError(f"Wrong type for {name}")
    return payload

class Wire:
    def __init__(self, spec, record):
        self.spec, self.record = spec,record
        self.receipts, self.urls, self.clients = {},{},{}
        self.stack=AsyncExitStack()
        self.monitor=WorkflowMonitor(Baseline() if spec["policy"]=="off" else
            MonPolyEnforcer(MFOTLPolicy(POLICY,SIGNATURE),monpoly_path=os.environ.get("MONPOLY_PATH") or shutil.which("monpoly")))
    async def __aenter__(self):
        self.http=await self.stack.enter_async_context(httpx.AsyncClient(timeout=10,trust_env=False))
        for name in ROLES[self.spec["suite"]]:
            self.receipts[name]=[]
            self.urls[name]=await self.stack.enter_async_context(serve(self.spec["protocol"],name,self.receipts[name]))
        return self
    async def __aexit__(self,*exc):
        for client in self.clients.values():
            await client.close()
        await self.stack.aclose()
    async def event(self, event, t):
        await self.monitor.record_trusted_event(event,t)
        self.record("history",event=event,t=t)
    async def send(self, sender, target, kind, data, t):
        payload=validate({"message_type":kind, **data})
        before=len(self.receipts[target])
        if self.spec["protocol"]=="nlip":
            client=NLIPClient(sender,self.urls,self.monitor,validate,self.http)
            start=perf_counter_ns()
            result=await client.send(target,structured_message(payload),timestamp=t)
            allowed,reason=result.allowed,result.reason
        else:
            key=sender,target
            if key not in self.clients:
                client=FormalA2AClient(sender,target,self.monitor)
                await client.connect(self.urls[target],self.http)
                self.clients[key]=client
            start=perf_counter_ns()
            result=await self.clients[key].send(payload,timestamp=t)
            allowed,reason=result.accepted,result.reason
        elapsed=perf_counter_ns()-start
        self.record("send",sender=sender,recipient=target,payload=payload,t=t,allowed=allowed,reason=reason,
                    monitor_ns=self.monitor.elapsed_ns,send_ns=elapsed)
        observed=self.receipts[target][before:]
        if len(observed)!=int(allowed):
            raise RuntimeError("Sender decision and HTTP receipt disagree")
        if not allowed:
            if "Policy violation: @" not in reason:
                raise RuntimeError(f"Non-policy rejection: {reason}")
            return None
        raw,=observed
        data=raw["content"] if self.spec["protocol"]=="nlip" else raw
        self.record("receipt",sender=sender,recipient=target,wire=raw,payload=data,t=t)
        return data
