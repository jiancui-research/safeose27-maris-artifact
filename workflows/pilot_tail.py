"""Finish the empty-cohort handoff of each original q11 pilot without rerunning its model call."""
import asyncio
import json
import time
from workflows.run import load, Wire, model_action, applications, score, write
from pathlib import Path
import sys

async def finish(folder):
    original=[json.loads(l) for l in (folder/"events.jsonl").read_text().splitlines()]
    spec=original[0]["spec"]
    query,=[e for e in original if e.get("name")=="query_patients"]
    reply,=[e for e in original if e["kind"]=="response"]
    assert not query["result"] and not any(e["kind"]=="receipt" for e in original)
    events=[]
    with (folder/"continuation.jsonl").open("x",buffering=1) as fp:
        def rec(kind,**kw):
            row=dict(kind=kind,seq=len(original)+len(events),**kw)
            events.append(row);fp.write(json.dumps(row)+"\n")
        async def ask(r,i,c): return await model_action(r,i,c,rec)
        async with Wire(spec,rec) as w:
            start=time.monotonic()
            result=await applications.route_cohort(w,query["result"],json.loads(reply["raw"])["destinations"],ask,rec)
            rec("final",result=result)
            rec("end",seconds=time.monotonic()-start,status="ok",detail="")
    assert any(e["kind"]=="receipt" for e in events) and any(e["kind"]=="response" for e in events)
    print(spec["key"],events[-1]["seconds"])
if __name__=="__main__":
    async def main():
        await asyncio.gather(*(finish(f) for f in Path(sys.argv[1]).glob("hospital*/") if not (f/"continuation.jsonl").exists()))
    asyncio.run(main())
