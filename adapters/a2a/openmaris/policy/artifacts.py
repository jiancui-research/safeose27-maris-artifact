"""
MFOTL artifact generation from OpenMaris agent definitions.

Provides a lightweight developer-facing interface to derive action
predicates/signatures directly from agent specs so enforcement artifacts stay
aligned with pre-execution validation behavior.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any, Optional

from .mfotl import STANDARD_PREDICATES, Predicate, generate_signature

if TYPE_CHECKING:
    from ..agent import AgentSpec, FormalAgent


def extract_message_schemas(send_info_spec: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """
    Extract send_info schemas from either legacy or flattened format.
    """
    if not isinstance(send_info_spec, dict):
        return {}

    if "message_schemas" in send_info_spec:
        nested = send_info_spec.get("message_schemas", {})
        return nested if isinstance(nested, dict) else {}

    reserved = {"to_agents", "allowed_fields", "blocked_fields"}
    schemas: dict[str, dict[str, Any]] = {}
    for key, value in send_info_spec.items():
        if key in reserved:
            continue
        if isinstance(value, dict) and (
            "params" in value or "required_fields" in value or "description" in value
        ):
            schemas[key] = value
    return schemas


def _sanitize_predicate_suffix(raw_name: str) -> str:
    return re.sub(r"\W+", "_", raw_name).strip("_")


def _to_type_name(type_spec: Any) -> str:
    if isinstance(type_spec, dict):
        return _to_type_name(type_spec.get("type"))

    if isinstance(type_spec, type):
        python_type_map: dict[type[Any], str] = {
            str: "string",
            int: "int",
            float: "float",
            bool: "bool",
            list: "string",
            dict: "string",
        }
        return python_type_map.get(type_spec, "string")

    if isinstance(type_spec, str):
        normalized = type_spec.lower()
        string_type_map: dict[str, str] = {
            "str": "string",
            "string": "string",
            "int": "int",
            "integer": "int",
            "float": "float",
            "number": "float",
            "bool": "bool",
            "boolean": "bool",
            "list": "string",
            "array": "string",
            "dict": "string",
            "object": "string",
        }
        return string_type_map.get(normalized, "string")

    return "string"


@dataclass
class ToolInfo:
    """Tool definition extracted from an agent."""

    name: str
    description: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    return_schema: dict[str, Any] = field(default_factory=dict)


@dataclass
class AgentInfo:
    """Agent definition used for artifact generation."""

    agent_id: str
    description: str = ""
    allowed_actions: dict[str, dict] = field(default_factory=dict)
    tools: list[ToolInfo] = field(default_factory=list)


@dataclass
class ActionDefinition:
    """Action predicate definition for MFOTL signatures."""

    name: str
    params: list[tuple[str, str]]

    @property
    def arg_types(self) -> list[str]:
        return [type_name for _, type_name in self.params]

    def to_predicate(self) -> Predicate:
        return Predicate(name=self.name, arg_types=self.arg_types)

    def to_sig(self) -> str:
        return self.to_predicate().to_signature()


@dataclass
class ActionConfig:
    """
    Generated artifacts for MFOTL policy enforcement.
    """

    config: dict
    actions: list[ActionDefinition]
    signature: str
    sig_path: Optional[str] = None


class ActionGenerator:
    """
    Deterministically generate MFOTL artifacts from agent specs.
    """

    def extract_agent_info_from_specs(
        self, agents: list["FormalAgent | AgentSpec"]
    ) -> list[AgentInfo]:
        """Deprecated alias kept for parity."""
        return self._extract_agent_info(agents)

    def generate(
        self,
        agents: list["FormalAgent | AgentSpec"],
        output_dir: Optional[str] = None,
        use_case_name: str = "actions",
        force: bool = False,
    ) -> ActionConfig:
        """
        Generate action predicates and MFOTL signature from agent definitions.
        """
        infos = self._extract_agent_info(agents)
        config = {
            "agents": {
                info.agent_id: {
                    "description": info.description,
                    "allowed_actions": info.allowed_actions,
                }
                for info in infos
            }
        }

        actions = self._extract_actions(infos)
        predicates = [action.to_predicate() for action in actions]
        predicates.extend(STANDARD_PREDICATES)
        signature = generate_signature(self._dedupe_predicates(predicates))

        sig_path: Optional[str] = None
        if output_dir is not None:
            output_path = Path(output_dir)
            output_path.mkdir(parents=True, exist_ok=True)
            target = output_path / f"{use_case_name}.sig"
            if force or not target.exists():
                target.write_text(signature)
            sig_path = str(target)

        return ActionConfig(
            config=config,
            actions=actions,
            signature=signature,
            sig_path=sig_path,
        )

    def _extract_agent_info(self, agents: list["FormalAgent | AgentSpec"]) -> list[AgentInfo]:
        infos: list[AgentInfo] = []
        for agent in agents:
            spec: Any
            if hasattr(agent, "spec"):
                spec = agent.spec
            else:
                spec = agent

            tools: list[ToolInfo] = []
            for action_name, action_spec in spec.allowed_actions.items():
                if not isinstance(action_spec, dict):
                    continue
                if action_spec.get("type") == "tool":
                    tools.append(
                        ToolInfo(
                            name=action_name,
                            description=action_spec.get("description", ""),
                            params=action_spec.get("args", {}),
                            return_schema=action_spec.get("return_schema", {}),
                        )
                    )

            infos.append(
                AgentInfo(
                    agent_id=spec.agent_id,
                    description=spec.description,
                    allowed_actions=spec.allowed_actions,
                    tools=tools,
                )
            )
        return infos

    def _extract_actions(self, agent_infos: list[AgentInfo]) -> list[ActionDefinition]:
        actions: list[ActionDefinition] = []
        seen: set[tuple[str, tuple[str, ...]]] = set()
        reserved = {"send_info", "task_complete", "receive_info"}

        for info in agent_infos:
            for action_name, action_spec in info.allowed_actions.items():
                if action_name in reserved:
                    continue

                params: list[tuple[str, str]] = [("agent", "string")]
                if isinstance(action_spec, dict):
                    arg_specs = action_spec.get("args", {})
                    if isinstance(arg_specs, dict):
                        for arg_name in sorted(arg_specs.keys()):
                            params.append((arg_name, _to_type_name(arg_specs[arg_name])))
                self._append_action(actions, seen, ActionDefinition(name=action_name, params=params))

            send_info_spec = info.allowed_actions.get("send_info", {})
            if not isinstance(send_info_spec, dict):
                continue

            schemas = extract_message_schemas(send_info_spec)
            for message_type, schema in schemas.items():
                if not isinstance(schema, dict):
                    continue

                suffix = _sanitize_predicate_suffix(message_type)
                if not suffix:
                    continue

                params = [("from", "string"), ("to", "string")]
                required_fields = schema.get("params", schema.get("required_fields", {}))
                if isinstance(required_fields, dict):
                    for field_name in sorted(required_fields.keys()):
                        params.append((field_name, _to_type_name(required_fields[field_name])))

                self._append_action(
                    actions,
                    seen,
                    ActionDefinition(name=f"send_{suffix}", params=params),
                )

        return actions

    def _append_action(
        self,
        actions: list[ActionDefinition],
        seen: set[tuple[str, tuple[str, ...]]],
        action: ActionDefinition,
    ) -> None:
        key = (action.name, tuple(action.arg_types))
        if key in seen:
            return
        seen.add(key)
        actions.append(action)

    def _dedupe_predicates(self, predicates: list[Predicate]) -> list[Predicate]:
        deduped: list[Predicate] = []
        seen: set[tuple[str, tuple[str, ...]]] = set()
        for predicate in predicates:
            key = (predicate.name, tuple(predicate.arg_types))
            if key in seen:
                continue
            seen.add(key)
            deduped.append(predicate)
        return deduped
