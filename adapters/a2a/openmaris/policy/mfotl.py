"""
MFOTL (Metric First-Order Temporal Logic) utilities.

Provides parsing, validation, and generation of MFOTL formulas
and signatures for policy definition.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Optional

if TYPE_CHECKING:
    from ..agent import AgentSpec


@dataclass
class Predicate:
    """
    MFOTL predicate definition.

    Represents an event type with its argument types.
    """
    name: str
    arg_types: list[str] = field(default_factory=list)

    def to_signature(self) -> str:
        """Generate signature line for this predicate."""
        if not self.arg_types:
            return f"{self.name}()"
        return f"{self.name}({','.join(self.arg_types)})"

    @classmethod
    def from_signature(cls, sig_line: str) -> "Predicate":
        """Parse predicate from signature line."""
        match = re.match(r"(\w+)\(([^)]*)\)", sig_line.strip())
        if not match:
            raise ValueError(f"Invalid predicate signature: {sig_line}")

        name = match.group(1)
        args_str = match.group(2).strip()

        if not args_str:
            return cls(name=name, arg_types=[])

        arg_types = [a.strip() for a in args_str.split(",")]
        return cls(name=name, arg_types=arg_types)


@dataclass
class MFOTLPolicy:
    """
    MFOTL policy definition.

    Contains a formula and optional signature defining the predicates.

    Example:
        policy = MFOTLPolicy('''
            # Must query before sending data
            ALWAYS (
                send_info(agent, recipient, type, data)
                IMPLIES
                ONCE[0,300] query_data(agent, table)
            )
        ''')
    """
    formula: str
    signature: Optional[str] = None
    predicates: list[Predicate] = field(default_factory=list)
    name: str = "policy"

    def __post_init__(self) -> None:
        """Parse formula and extract predicates."""
        self.formula = self._clean_formula(self.formula)

        if self.signature:
            self.predicates = parse_signature(self.signature)
        else:
            # Auto-extract predicates from formula
            self.predicates = self._extract_predicates()

    def _clean_formula(self, formula: str) -> str:
        """Remove comments and normalize whitespace."""
        lines = []
        for line in formula.split("\n"):
            # Remove comments
            if "#" in line:
                line = line[:line.index("#")]
            line = line.strip()
            if line:
                lines.append(line)
        return " ".join(lines)

    def _extract_predicates(self) -> list[Predicate]:
        """Extract predicate definitions from formula."""
        # Find all predicate calls: name(arg1, arg2, ...)
        pattern = r"(\w+)\(([^)]*)\)"
        matches = re.findall(pattern, self.formula)

        predicates = {}
        # MFOTL keywords to exclude
        keywords = {
            "ALWAYS", "EVENTUALLY", "ONCE", "HISTORICALLY",
            "SINCE", "UNTIL", "NEXT", "PREVIOUS",
            "AND", "OR", "NOT", "IMPLIES", "IFF",
            "EXISTS", "FORALL", "TRUE", "FALSE",
        }

        for name, args_str in matches:
            if name.upper() in keywords:
                continue

            args = [a.strip() for a in args_str.split(",") if a.strip()]

            if name not in predicates:
                # Infer types from argument names
                arg_types = []
                for arg in args:
                    if arg.isdigit():
                        arg_types.append("int")
                    elif arg.startswith('"') or arg.startswith("'"):
                        arg_types.append("string")
                    else:
                        # Default to string for variables
                        arg_types.append("string")

                predicates[name] = Predicate(name=name, arg_types=arg_types)

        return list(predicates.values())

    def get_signature(self) -> str:
        """Generate signature text from predicates."""
        if self.signature:
            return self.signature
        return generate_signature(self.predicates)

    def get_formula(self) -> str:
        """Get cleaned formula text."""
        return self.formula

    def validate(self) -> tuple[bool, str]:
        """
        Validate policy syntax.

        Returns:
            (is_valid, error_message) tuple
        """
        if not self.formula:
            return False, "Empty formula"

        # Check for balanced parentheses
        depth = 0
        for char in self.formula:
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            if depth < 0:
                return False, "Unbalanced parentheses"

        if depth != 0:
            return False, "Unbalanced parentheses"

        # Check for temporal operators
        temporal_ops = ["ALWAYS", "EVENTUALLY", "ONCE", "SINCE", "UNTIL", "NEXT", "PREVIOUS"]
        has_temporal = any(op in self.formula.upper() for op in temporal_ops)

        if not has_temporal and not self.predicates:
            return False, "No temporal operators or predicates found"

        return True, "Valid"


def parse_signature(sig_text: str) -> list[Predicate]:
    """
    Parse MFOTL signature file content.

    Args:
        sig_text: Signature file content

    Returns:
        List of Predicate objects

    Example signature format:
        send_info(string,string,string,string)
        query_data(string,string)
        task_complete(string,string,int)
    """
    predicates = []

    for line in sig_text.strip().split("\n"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue

        try:
            pred = Predicate.from_signature(line)
            predicates.append(pred)
        except ValueError:
            continue

    return predicates


def generate_signature(predicates: list[Predicate]) -> str:
    """
    Generate MFOTL signature file content.

    Args:
        predicates: List of Predicate objects

    Returns:
        Signature file content
    """
    lines = []
    for pred in predicates:
        lines.append(pred.to_signature())
    return "\n".join(lines)


# Standard predicates for OpenMaris actions
STANDARD_PREDICATES = [
    Predicate("send_info", ["string", "string", "string", "string"]),
    Predicate("receive_info", ["string", "string", "string", "string"]),
    Predicate("task_complete", ["string", "string", "int"]),
]


def get_standard_signature() -> str:
    """Get standard signature including all built-in predicates."""
    return generate_signature(STANDARD_PREDICATES)


def generate_signature_from_spec(spec: AgentSpec) -> list[Predicate]:
    """
    Generate MFOTL predicates from an AgentSpec.

    Introspects allowed_actions to create typed predicates suitable
    for MFOTL signature files.

    Args:
        spec: AgentSpec defining agent permissions

    Returns:
        List of Predicate objects
    """
    type_map = {str: "string", int: "int", float: "float", bool: "int"}
    predicates = []

    for action_name, action_spec in spec.allowed_actions.items():
        if action_name == "send_info":
            predicates.append(
                Predicate("send_info", ["string", "string", "string", "string"])
            )
        elif action_name == "task_complete":
            predicates.append(
                Predicate("task_complete", ["string", "string", "int"])
            )
        elif action_name == "receive_info":
            predicates.append(
                Predicate("receive_info", ["string", "string", "string", "string"])
            )
        else:
            # Tool action: agent_id + each arg
            arg_types = ["string"]  # agent_id is always first
            args = action_spec.get("args", {})
            for _arg_name, arg_type_spec in args.items():
                if isinstance(arg_type_spec, dict):
                    py_type = arg_type_spec.get("type", str)
                else:
                    py_type = arg_type_spec
                arg_types.append(type_map.get(py_type, "string"))
            predicates.append(Predicate(action_name, arg_types))

    return predicates
