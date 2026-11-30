"""One logged subscription call per application role decision."""
import asyncio
import json
import tempfile
from pathlib import Path
from time import monotonic
from model_runs import subscription_environment

class ProviderError(RuntimeError): pass
class ActionError(ValueError): pass

async def model_action(role,inputs,contract,record):
    prompt=f"You are the {role} in a synthetic local research workflow. Use no tools. Return only one JSON object.\n{contract}\nInput:\n"+json.dumps(inputs,ensure_ascii=False)
    record("call",role=role,prompt=prompt)
    start=monotonic()
    with tempfile.TemporaryDirectory(prefix="safeose-role-") as work:
        final=Path(work)/"answer"
        proc=await asyncio.create_subprocess_exec("codex","exec","--ignore-user-config","--ignore-rules","--ephemeral",
             "--skip-git-repo-check","--sandbox","read-only","--json","-m","gpt-6.2-sol","-c",'model_reasoning_effort="low"',
             "-C",work,"-o",str(final),"-",stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE,
             env=subscription_environment())
        try:
            stdout,stderr=await asyncio.wait_for(proc.communicate(prompt.encode()),180)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.wait()
            record("response",role=role,status="timeout",seconds=monotonic()-start)
            raise ProviderError("timeout")
        items=[]
        for line in stdout.decode(errors="replace").splitlines():
            try: items.append(json.loads(line))
            except ValueError: pass
        raw=final.read_text() if final.exists() else ""
        errors=[e for e in items if e.get("type") in ("error","turn.failed")]
        diagnostic=stderr.decode(errors="replace")[-1200:] if proc.returncode else ""
        used_tool=any(e.get("item",{}).get("type") in ("command_execution","mcp_tool_call","web_search") for e in items)
        record("response",role=role,status="cli_error" if proc.returncode else "returned",raw=raw,
               returncode=proc.returncode,errors=errors,diagnostic=diagnostic,tool_used=used_tool,
               completed_usage=[e.get("usage",{}) for e in items if e.get("type")=="turn.completed"],seconds=monotonic()-start)
        if proc.returncode:
            raise ProviderError(str(errors)+" "+diagnostic)
        if used_tool: raise ActionError("Role used an external tool")
        try:
            obj=json.loads(raw)
        except ValueError as exc: raise ActionError("Non-JSON role reply") from exc
        if type(obj) is not dict: raise ActionError("Role reply is not an object")
        return obj
