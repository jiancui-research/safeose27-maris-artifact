"""Project workload from ordinary held-out pilot journals before starting the main grid."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

from workflow_report import DESIGN, read_trial


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pilot", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--jobs", type=int, default=8)
    a = p.parse_args()
    rows = []
    for spec in DESIGN["schedule"]:
        if spec["phase"] != "pilot":
            continue
        events = read_trial(a.pilot, spec)["events"]
        if not any(
            e["kind"] == "call" and any(x["kind"] == "receipt" for x in events[:i])
            for i, e in enumerate(events)
        ):
            raise ValueError(f"No receiver decision after delivery in {spec['key']}")
        rows.append(
            dict(
                key=spec["key"],
                calls=sum(e["kind"] == "call" for e in events),
                seconds=sum(e["seconds"] for e in events if e["kind"] == "end"),
            )
        )
    factor = DESIGN["main"] / len(rows)
    result = dict(
        utc=datetime.now(timezone.utc).isoformat(),
        pilot=rows,
        jobs=a.jobs,
        planned_workflows=DESIGN["main"],
        estimated_calls=sum(r["calls"] for r in rows) * factor,
        ideal_parallel_minutes=sum(r["seconds"] for r in rows) * factor / (60 * a.jobs),
    )
    with a.output.open("x") as f:
        json.dump(result, f, indent=2)
    print(
        result["estimated_calls"],
        "calls;",
        round(result["ideal_parallel_minutes"], 1),
        "minutes",
    )


if __name__ == "__main__":
    main()
