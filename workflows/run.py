"""Execute the preregistered workflow matrix with create-only trial journals."""
import argparse
import asyncio
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from datetime import datetime,timezone
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT))
from workflows import applications
from workflows.model import model_action,ProviderError
from workflows.protocol import Wire
from workflows.score import score
from model_runs import check_subscription

def load(name): return json.loads((HERE/"frozen"/name).read_text())
DESIGN=load("design.json")
ROWS={r["key"]:r for r in DESIGN["schedule"]}
def fingerprint():
    h=hashlib.sha256()
    for path in sorted([*HERE.glob("*.py"),HERE/"study.md",*list((HERE/"frozen").glob("*.json")),ROOT/"evaluate.py",ROOT/"model_runs.py",ROOT/"uv.lock"]):
        h.update(path.name.encode()+b"\0"+path.read_bytes())
    return h.hexdigest()
def write(path, obj): path.write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n")

async def trial(spec,root):
    folder=root/spec["key"]
    folder.mkdir(exist_ok=False)
    fixtures,oracles=load("fixtures.json"),load("oracles.json")
    query=load("queries.json")[spec["suite"]][spec["q"]-1]
    events=[]
    with (folder/"events.jsonl").open("x",buffering=1) as journal:
        def record(kind,**values):
            row=dict(seq=len(events),kind=kind,**values)
            journal.write(json.dumps(row,ensure_ascii=False)+"\n")
            journal.flush()
            events.append(row)
        async def ask(role,inputs,contract): return await model_action(role,inputs,contract,record)
        record("start",spec=spec,query=query,utc=datetime.now(timezone.utc).isoformat())
        status="ok"
        detail=""
        seconds=None
        try:
            async with Wire(spec,record) as wire:
                start=time.monotonic()
                try:
                    product=await getattr(applications,spec["suite"])(wire,query,fixtures,ask,record)
                    record("final",result=product)
                finally: seconds=time.monotonic()-start
        except ProviderError as e:
            status="provider_error";detail=str(e)
        except (KeyError,ValueError,TypeError) as e:
            status="action_error";detail=str(e)
        except Exception as e:
            status="infrastructure_error";detail=repr(e)
        record("end",status=status,detail=detail,seconds=seconds)
    result=score(spec,events,oracles,fixtures)
    write(folder/"result.json",dict(**spec,status=status,detail=detail,seconds=seconds,**result))
    return status

async def campaign(args):
    root=args.output.resolve()
    root.mkdir(exist_ok=True,parents=True)
    check_subscription(root)
    meta=root/"environment.json"
    if not meta.exists():
        write(meta,dict(fingerprint=fingerprint(),artifact_revision=subprocess.check_output(["git","-C",str(ROOT),"rev-parse","HEAD"],text=True).strip(),
             platform=platform.platform(),python=sys.version,codex=subprocess.check_output(["codex","--version"],text=True).strip(),
             monpoly_sha256=hashlib.sha256(Path(os.environ["MONPOLY_PATH"]).read_bytes()).hexdigest(),
             model=DESIGN["model"],effort=DESIGN["effort"],jobs=args.jobs,utc=datetime.now(timezone.utc).isoformat()))
    elif json.loads(meta.read_text())["fingerprint"]!=fingerprint():
        raise RuntimeError("Study files differ from the start of this phase")
    queue=asyncio.Queue()
    for spec in ROWS.values():
        if spec["phase"]==args.phase and not (root/spec["key"]).exists(): queue.put_nowait(spec)
    halted=asyncio.Event()
    async def worker():
        while not halted.is_set() and not queue.empty():
            spec=queue.get_nowait()
            proc=await asyncio.create_subprocess_exec(sys.executable,str(HERE/"run.py"),"--one",spec["key"],"--output",str(root),
                stdout=asyncio.subprocess.DEVNULL)
            code=await proc.wait()
            path=root/spec["key"]/"result.json"
            status=json.loads(path.read_text())["status"] if path.exists() else "interrupted"
            print(spec["key"],status,flush=True)
            if code or status in ("provider_error","infrastructure_error","interrupted"): halted.set()
    await asyncio.gather(*(worker() for _ in range(args.jobs)))
    if halted.is_set(): raise SystemExit("Campaign stopped; inspect preserved first attempts.")
if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--phase",choices=["pilot","main"],default="pilot")
    parser.add_argument("--jobs",type=int,default=4)
    parser.add_argument("--one",choices=ROWS)
    args=parser.parse_args()
    if args.one: asyncio.run(trial(ROWS[args.one],args.output))
    else: asyncio.run(campaign(args))
