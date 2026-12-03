import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "hospitalgpt.py"
YAML_PATH = ROOT / "examples" / "hospitalgpt_assets" / "hospitalgpt.yaml"
SIG_PATH = ROOT / "examples" / "hospitalgpt_assets" / "hospitalgpt.sig"


def _run_hospitalgpt(*args: str) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    env["PYTHONPATH"] = str(ROOT)

    return subprocess.run(
        [sys.executable, str(EXAMPLE), *args],
        check=True,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )


def test_generates_compatible_yaml_and_sig() -> None:
    _run_hospitalgpt("--generate-artifacts")

    assert YAML_PATH.exists()
    assert SIG_PATH.exists()

    sig = SIG_PATH.read_text(encoding="utf-8")
    assert "get_patients_by_condition(agent:string" in sig
    assert "send_selection_criteria(from:string,to:string" in sig


def test_workflow_runs_with_blocked_action_examples() -> None:
    result = _run_hospitalgpt()
    output = result.stdout

    assert "Policy blocked action example (expected BLOCKED): BLOCKED" in output
    assert "Recipient blocked action example (expected BLOCKED): BLOCKED" in output
    assert "Workflow summary:" in output
