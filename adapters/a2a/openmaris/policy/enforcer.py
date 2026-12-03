"""
Policy enforcers for MFOTL policy checking.

Provides implementations for checking events against MFOTL policies,
including MonPoly integration and in-memory enforcement.
"""

import os
import subprocess
import tempfile
from pathlib import Path
from typing import Optional

from ..monitor import PolicyEnforcer
from .mfotl import MFOTLPolicy, get_standard_signature


class InMemoryEnforcer(PolicyEnforcer):
    """
    Simple in-memory policy enforcer.

    Tracks event history and applies basic rules without
    full MFOTL checking. Useful for testing and simple policies.

    Supports:
    - Required predecessor events (ONCE/IMPLIES patterns)
    - Event rate limiting
    - Field value constraints
    """

    def __init__(self, rules: Optional[list[dict]] = None):
        """
        Initialize enforcer with rules.

        Args:
            rules: List of rule dicts defining constraints

        Rule format:
            {
                "type": "requires_predecessor",
                "event": "send_info",
                "predecessor": "query_data",
                "window": 300  # seconds
            }
            {
                "type": "rate_limit",
                "event": "send_info",
                "max_count": 10,
                "window": 60  # seconds
            }
        """
        self.rules = rules or []
        self.event_history: list[tuple[int, str]] = []

    def would_violate(self, proposed_event: str, timestamp: int) -> tuple[bool, str]:
        """
        Check if proposed event would violate any rule.

        Args:
            proposed_event: MFOTL event string
            timestamp: Event timestamp

        Returns:
            (would_violate, reason) tuple
        """
        # Parse event name from string
        event_name = self._parse_event_name(proposed_event)

        for rule in self.rules:
            rule_type = rule.get("type")
            target_event = rule.get("event")

            # Only check rules for this event type
            if target_event and target_event != event_name:
                continue

            if rule_type == "requires_predecessor":
                predecessor = rule.get("predecessor")
                window = rule.get("window", 300)

                # Check if predecessor exists in window
                found = False
                for ts, event in self.event_history:
                    if timestamp - ts <= window:
                        if self._parse_event_name(event) == predecessor:
                            found = True
                            break

                if not found:
                    return True, f"Missing required predecessor '{predecessor}' within {window}s"

            elif rule_type == "rate_limit":
                max_count = rule.get("max_count", 10)
                window = rule.get("window", 60)

                # Count events in window
                count = 0
                for ts, event in self.event_history:
                    if timestamp - ts <= window:
                        if self._parse_event_name(event) == event_name:
                            count += 1

                if count >= max_count:
                    return True, f"Rate limit exceeded: {count}/{max_count} in {window}s"

        return False, ""

    def add_event(self, event: str, timestamp: int) -> None:
        """Add event to history."""
        self.event_history.append((timestamp, event))

        # Prune old events (keep last hour)
        cutoff = timestamp - 3600
        self.event_history = [
            (ts, e) for ts, e in self.event_history if ts >= cutoff
        ]

    def _parse_event_name(self, event: str) -> str:
        """Extract event name from MFOTL event string."""
        if "(" in event:
            return event[:event.index("(")]
        return event

    def clear(self) -> None:
        """Clear event history."""
        self.event_history.clear()


class MonPolyEnforcer(PolicyEnforcer):
    """
    MFOTL policy enforcer using MonPoly.

    Provides full MFOTL policy checking via the MonPoly binary.
    MonPoly must be installed and accessible.

    MonPoly location can be specified via:
    - monpoly_path parameter
    - MONPOLY_PATH environment variable
    - Default: /home/exouser/.opam/4.11.1/bin/monpoly
    """

    DEFAULT_MONPOLY_PATH = "/home/exouser/.opam/4.11.1/bin/monpoly"

    def __init__(
        self,
        policy: MFOTLPolicy,
        monpoly_path: Optional[str] = None,
        signature: Optional[str] = None,
    ):
        """
        Initialize MonPoly enforcer.

        Args:
            policy: MFOTL policy to enforce
            monpoly_path: Path to MonPoly binary
            signature: Custom signature (uses policy signature if not provided)
        """
        self.policy = policy
        self.monpoly_path = (
            monpoly_path
            or os.environ.get("MONPOLY_PATH")
            or self.DEFAULT_MONPOLY_PATH
        )
        self.signature = signature or policy.get_signature()

        # Event history as MFOTL log lines
        self.event_history: list[str] = []
        self._current_timestamp: Optional[int] = None

        # Verify MonPoly is available
        if not self._check_monpoly():
            raise RuntimeError(
                f"MonPoly not found at {self.monpoly_path}. "
                "Install MonPoly or set MONPOLY_PATH environment variable."
            )

    def _check_monpoly(self) -> bool:
        """Check if MonPoly binary is available."""
        return Path(self.monpoly_path).exists()

    def would_violate(self, proposed_event: str, timestamp: int) -> tuple[bool, str]:
        """
        Check if proposed event would violate policy.

        Runs MonPoly on event history + proposed event to check
        for violations.

        Args:
            proposed_event: MFOTL event string
            timestamp: Event timestamp

        Returns:
            (would_violate, reason) tuple
        """
        # Build log with proposed event
        log_lines = self.event_history.copy()

        # Add timestamp if new
        if self._current_timestamp != timestamp:
            log_lines.append(f"@{timestamp}")

        log_lines.append(proposed_event)

        # Run MonPoly
        violations = self._run_monpoly(log_lines)

        if violations:
            return True, f"Policy violation: {violations[0]}"

        return False, ""

    def add_event(self, event: str, timestamp: int) -> None:
        """Add event to history."""
        if self._current_timestamp != timestamp:
            self.event_history.append(f"@{timestamp}")
            self._current_timestamp = timestamp

        self.event_history.append(event)

    def _run_monpoly(self, log_lines: list[str]) -> list[str]:
        """
        Run MonPoly on log and return violations.

        Args:
            log_lines: MFOTL log lines

        Returns:
            List of violation messages
        """
        with tempfile.TemporaryDirectory() as tmpdir:
            # Write signature file
            sig_path = Path(tmpdir) / "policy.sig"
            sig_content = self.signature
            if not sig_content:
                sig_content = get_standard_signature()
            sig_path.write_text(sig_content)

            # Write formula file
            formula_path = Path(tmpdir) / "policy.mfotl"
            formula_path.write_text(self.policy.get_formula())

            # Write log file
            log_path = Path(tmpdir) / "events.log"
            log_path.write_text("\n".join(log_lines))

            # Run MonPoly
            try:
                result = subprocess.run(
                    [
                        self.monpoly_path,
                        "-sig", str(sig_path),
                        "-formula", str(formula_path),
                        "-log", str(log_path),
                        "-negate",  # Report when formula is violated
                    ],
                    capture_output=True,
                    text=True,
                    timeout=10,
                )

                stdout = result.stdout.strip()
                stderr = result.stderr.strip()

                # Fail closed. MonPoly exits non-zero on a parse error, for
                # instance an undefined predicate, and prints nothing to
                # stdout. Reading stdout alone takes that for "no rule
                # matched", so an event the signature does not declare would be
                # allowed and then recorded, and every later check would replay
                # it. Report it as a violation instead.
                if result.returncode != 0:
                    return [f"MonPoly rejected the input: {stderr or stdout or 'no output'}"]

                # MonPoly says it will not evaluate a formula by printing this
                # and exiting 0, which is not a verdict either.
                if "not monitorable" in stdout.lower():
                    return [f"policy formula is not monitorable: {stdout.splitlines()[0]}"]

                # Parse violations from output
                violations = []
                for line in stdout.split("\n"):
                    if line.strip() and not line.startswith("#"):
                        violations.append(line.strip())

                return violations

            except subprocess.TimeoutExpired:
                return ["MonPoly timeout"]
            except Exception as e:
                return [f"MonPoly error: {e}"]

    def clear(self) -> None:
        """Clear event history."""
        self.event_history.clear()
        self._current_timestamp = None

    def get_log(self) -> str:
        """Get current event log."""
        return "\n".join(self.event_history)
