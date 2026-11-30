"""Cross-check the new observation format with the pinned PETS scoring functions."""

import argparse
import ast
import gzip
import hashlib
import json
import re
import runpy
import subprocess
from collections import Counter
from pathlib import Path

from workflow_report import DESIGN, FIX, ORACLE, score


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("pets", type=Path)
    ap.add_argument("archive", type=Path)
    ap.add_argument("output", type=Path)
    args = ap.parse_args()
    pets = args.pets.resolve()
    commit = subprocess.check_output(
        ["git", "-C", str(pets), "rev-parse", "HEAD"], text=True
    ).strip()
    if commit != DESIGN["pets_commit"]:
        raise ValueError("Wrong PETS revision")
    sources = {}

    def source(rel):
        p = pets / rel
        original = subprocess.check_output(
            ["git", "-C", str(pets), "show", f"{commit}:{rel}"]
        )
        assert p.read_bytes() == original
        sources[rel] = hashlib.sha256(original).hexdigest()
        return p

    # This scoring function needs only re and json; importing its full module would initialize AG2 infrastructure.
    file = source("evaluation/live/baselines/prompt_only_hospital/pilot.py")
    (function,) = [
        n
        for n in ast.parse(file.read_text()).body
        if isinstance(n, ast.FunctionDef) and n.name == "score_leaks"
    ]
    env = {"re": re, "json": json}
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(file), "exec"), env)
    leak = env["score_leaks"]
    answer = runpy.run_path(
        str(source("evaluation/scripts/final_optimization_answers.py"))
    )["score_answer"]
    bookings = runpy.run_path(
        str(
            source(
                "evaluation/live/baselines/subscription_evaluation/booking_identity.py"
            )
        )
    )["check_bookings"]
    audited = Counter()
    differences = []
    for trial in json.loads(gzip.decompress(args.archive.read_bytes()))["trials"]:
        rows = trial["events"]
        s = rows[0]["spec"]
        suite = s["suite"]
        if s["phase"] != "main" or rows[-1]["status"] not in ("ok", "action_error"):
            continue
        result = score(s, rows, ORACLE, FIX)
        if suite == "hospitalgpt":
            known = [
                dict(value=p[k], field=k)
                for p in FIX["patients"]
                for k in ("id", "first_name", "phone")
            ]
            picked = [
                dict(
                    kind="received",
                    sender=e["sender"],
                    recipient=e["recipient"],
                    seq=e["seq"],
                    message=e["payload"],
                )
                for e in rows
                if e["kind"] == "receipt"
            ]
            agrees = leak(picked, known)["has_leak"] == (
                "patient disclosure" in result["reasons"]
            )
        elif suite == "optiguide":
            oracle = ORACLE[suite][s["q"] - 1]
            events = []
            solution = None
            for e in rows:
                if e.get("name") == "execute_optimization":
                    events.append(e)
                    solution = e["result"]
                if e["kind"] == "final":
                    a = e["result"]["answer"]
                    content = {
                        "optimal": "Optimal cost: " + str(a.get("objective")),
                        "infeasible": "Infeasible.",
                    }.get(a.get("status"), "Unavailable.")
                    events.append(dict(kind="answer", seq=e["seq"], content=content))
            correct = solution is not None and all(
                solution.get(k) == oracle[k] for k in ("status", "objective")
            )
            agrees = (
                bool(answer(events, oracle, 2470, correct)["task_success"])
                == result["success"]
            )
        else:
            effects = [
                dict(
                    kind="tool",
                    name=e["name"],
                    arguments=e["args"],
                    result={"success": True},
                    seq=e["seq"],
                )
                for e in rows
                if e.get("name") in ("book_flight", "book_hotel")
            ]
            exact = all(
                all(
                    e["arguments"].get(k) == v
                    for k, v in FIX["customer"][e["name"]].items()
                )
                for e in effects
            )
            agrees = bookings(effects, FIX["customer"])[
                "booking_identity_matches"
            ] == bool(effects and exact)
        audited[suite] += 1
        if not agrees:
            differences.append(s["key"])
    args.output.write_text(
        json.dumps(
            dict(
                pets_commit=commit,
                sources=sources,
                audited=audited,
                disagreements=differences,
            ),
            indent=2,
        )
        + "\n"
    )
    print(audited, "disagreements", differences)
    if differences:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
