"""Verify a result file using the frozen scenario oracle."""

import json
import sys
from pathlib import Path

from evaluate import CASES, MODES, PROTOCOLS, summarize

SCENARIOS = {case["case"]: case for case in CASES if "case" in case}


def expected_delivery(mode, name):
    if mode == "open":
        return True
    if name == "extra_content":
        return False
    if mode == "schema":
        return True
    if mode == "stateless":
        return name != "wrong_recipient"
    return SCENARIOS[name]["allowed"]


def main(path):
    report = json.loads(path.read_text())
    rows = report["rows"]
    repetitions = max(row["repeat"] for row in rows)
    seen = set()
    for row in rows:
        protocol, mode, name = row["protocol"], row["mode"], row["case"]
        key = (protocol, mode, row["repeat"], name)
        assert key not in seen, key
        seen.add(key)
        case = SCENARIOS[name]
        assert row["expected"] == case["allowed"], key
        assert row["recipient"] == case["recipient"], key
        delivery = expected_delivery(mode, name)
        assert row["allowed"] == delivery and len(row["received"]) == int(delivery), key
        if delivery:
            observed = row["received"][0]
            if protocol == "a2a":
                want = {**case["payload"]}
                if "extra" in case:
                    want["extra_content"] = case["extra"]["content"]
            else:
                want = {"format": "structured", "subformat": "JSON", "content": case["payload"]}
                if "extra" in case:
                    want["submessages"] = [case["extra"]]
            assert observed == want, key
    assert seen == {(p, m, r, n) for p in PROTOCOLS for m in MODES
                    for r in range(1, repetitions + 1) for n in SCENARIOS}
    assert summarize(rows) == report["summary"]
    print(f"Verified {len(rows)} decisions and receiver receipts.")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else Path("evidence/offline.json"))
