"""
Reference Monitor for OpenMaris agents.

The reference monitor intercepts ALL agent actions and:
1. Validates action type is allowed
2. Validates field-level permissions
3. Validates argument types
4. Checks MFOTL policy (temporal constraints)
5. Logs to event buffer (only if allowed)
6. Returns allow/block decision
"""

from typing import TYPE_CHECKING, Any, Optional

from .action import Action, SendInfoAction, ToolCallAction

if TYPE_CHECKING:
    from .agent import AgentSpec


class FormatChecker:
    """
    Validates that LLM output conforms to predefined action format.
    Provides iterative feedback to guide LLM to correct format.
    """

    def __init__(self, allowed_actions: list[str]):
        """
        Args:
            allowed_actions: List of allowed action names
        """
        self.allowed_actions = set(allowed_actions)

    def validate(self, llm_output: dict) -> tuple[bool, str]:
        """
        Validate LLM structured output.

        Args:
            llm_output: LLM output (expected to be structured JSON)

        Returns:
            (is_valid, feedback_message) tuple
        """
        # Check if output is dict
        if not isinstance(llm_output, dict):
            return False, "Output must be a JSON object, not string or other type"

        # Check if 'action' field exists
        if "action" not in llm_output:
            return (
                False,
                'Output must contain \'action\' field. Example: {"action": "send_info", "args": {...}}',
            )

        action_name = llm_output["action"]

        # Check if action is allowed
        if action_name not in self.allowed_actions:
            allowed_list = ", ".join(sorted(self.allowed_actions))
            return False, f"Action '{action_name}' not allowed. Must be one of: {allowed_list}"

        # Check if 'args' field exists
        if "args" not in llm_output:
            return False, f"Output must contain 'args' field for action '{action_name}'"

        # Valid!
        return True, "Valid action format"


class BuiltInReferenceMonitor:
    """
    Reference monitor integrated into FormalAgent.
    Captures actions, transforms to MFOTL, logs, and checks policy.

    Supports:
    - Action name validation
    - Field-level access control (for send_info)
    - Argument type checking (for tool calls)
    - MFOTL logging
    - Policy enforcement (via external enforcer)
    """

    def __init__(self, spec: "AgentSpec", policy_enforcer: Optional["PolicyEnforcer"] = None):
        """
        Args:
            spec: AgentSpec with allowed_actions (dict or set)
            policy_enforcer: Optional MFOTL policy enforcer
        """
        self.spec = spec
        self.allowed_events = spec.get_action_names()
        self.event_buffer: list[tuple[int, str]] = []  # (timestamp, mfotl_event)
        self.blocked_events: list[tuple[int, str, str]] = []  # (timestamp, event, reason)
        self.policy_enforcer = policy_enforcer

    def capture_and_log(self, action: Action) -> tuple[bool, str]:
        """
        Capture action, CHECK POLICY, then log and execute if allowed.

        Flow:
        1. Capture action
        2. Check if event type is allowed
        3. Validate field-level permissions
        4. Transform to MFOTL
        5. Check policy (temporal logic check)
        6. Only if all checks pass: Append to log
        7. Return allowed/blocked with reason

        Args:
            action: Action to process

        Returns:
            (allowed, reason) tuple - True if allowed, False if blocked
        """
        # Step 1: Capture action type
        action_type = action.action_type

        # Step 2: Check if event type is allowed
        if action_type not in self.allowed_events:
            reason = f"Event '{action_type}' not in allowed events: {self.allowed_events}"
            self.blocked_events.append((action.timestamp, action_type, reason))
            return False, reason

        # Step 3: Field-level validation for send_info
        if isinstance(action, SendInfoAction):
            valid, error_msg = self._validate_send_info_fields(action)
            if not valid:
                reason = f"Field-level validation failed: {error_msg}"
                self.blocked_events.append((action.timestamp, action_type, reason))
                return False, reason

        # Step 4: Argument type validation for tool calls
        if isinstance(action, ToolCallAction):
            valid, error_msg = self._validate_argument_types(action)
            if not valid:
                reason = f"Type validation failed: {error_msg}"
                self.blocked_events.append((action.timestamp, action_type, reason))
                return False, reason

        # Step 5: Transform to MFOTL
        mfotl_events = action.to_mfotl()

        # Step 6: Check policy (temporal logic check)
        if self.policy_enforcer is not None:
            for mfotl_event in mfotl_events:
                violates, violation_reason = self.policy_enforcer.would_violate(
                    mfotl_event, action.timestamp
                )
                if violates:
                    reason = f"Policy violation: {violation_reason}"
                    self.blocked_events.append((action.timestamp, action_type, reason))
                    return False, reason

        # Step 7: All checks passed - Append all events to log
        for mfotl_event in mfotl_events:
            self.event_buffer.append((action.timestamp, mfotl_event))
            # Also add to policy enforcer history if present
            if self.policy_enforcer is not None:
                self.policy_enforcer.add_event(mfotl_event, action.timestamp)

        return True, "Action allowed"

    def _validate_send_info_fields(self, action: SendInfoAction) -> tuple[bool, str]:
        """
        Validate send_info action against field-level permissions.

        Checks:
        - to_agent is in allowed to_agents list
        - message schemas (if defined)
        - Only allowed_fields are sent
        - No blocked_fields are sent

        Returns:
            (is_valid, error_message) tuple
        """
        action_spec = self.spec.get_action_spec("send_info")
        if not action_spec:
            return True, ""  # No spec = no restrictions (backward compatible)

        # Check to_agent
        if "to_agents" in action_spec:
            allowed_recipients = action_spec["to_agents"]
            if action.to_agent not in allowed_recipients:
                return (
                    False,
                    f"Cannot send to '{action.to_agent}' (allowed: {allowed_recipients})",
                )

        # If message schemas are configured, enforce schema checks first.
        schemas = self._extract_message_schemas(action_spec)
        if schemas:
            info = action.info
            if not isinstance(info, dict):
                return False, "Message must be a dict when message schemas are enforced"

            message_type = info.get("message_type")
            if not isinstance(message_type, str) or not message_type:
                return (
                    False,
                    f"Missing 'message_type' field. Available types: {sorted(schemas.keys())}",
                )

            if message_type not in schemas:
                return (
                    False,
                    f"Invalid message_type '{message_type}'. Available: {sorted(schemas.keys())}",
                )

            schema = schemas[message_type]
            required_fields = schema.get("params", schema.get("required_fields", {}))
            optional_fields = schema.get("optional_fields", {})

            if not isinstance(required_fields, dict):
                return False, "Message schema 'params' must be a dict"
            if not isinstance(optional_fields, dict):
                return False, "Message schema 'optional_fields' must be a dict"

            for field_name, field_spec in required_fields.items():
                if field_name not in info:
                    return (
                        False,
                        f"Missing required field '{field_name}' for message_type '{message_type}'",
                    )
                valid, error = self._validate_schema_field(field_name, info[field_name], field_spec)
                if not valid:
                    return False, error

            for field_name, field_spec in optional_fields.items():
                if field_name in info:
                    valid, error = self._validate_schema_field(field_name, info[field_name], field_spec)
                    if not valid:
                        return False, error

            if not schema.get("allow_extra_fields", True):
                allowed = set(required_fields.keys()) | set(optional_fields.keys()) | {"message_type"}
                extra_fields = set(info.keys()) - allowed
                if extra_fields:
                    return False, f"Extra fields not allowed: {extra_fields}"

            return True, ""

        # Check fields in message
        info = action.info
        if isinstance(info, dict):
            info_fields = set(info.keys())

            # Check blocked fields
            if "blocked_fields" in action_spec:
                blocked = set(action_spec["blocked_fields"])
                violations = info_fields & blocked
                if violations:
                    return False, f"Attempting to send blocked fields: {violations}"

            # Check allowed fields
            if "allowed_fields" in action_spec:
                allowed = (
                    set(action_spec["allowed_fields"].keys())
                    if isinstance(action_spec["allowed_fields"], dict)
                    else set(action_spec["allowed_fields"])
                )
                violations = info_fields - allowed
                if violations:
                    return False, f"Attempting to send disallowed fields: {violations}"

        return True, ""

    def _extract_message_schemas(self, action_spec: dict) -> dict[str, dict[str, Any]]:
        """
        Extract send_info message schemas from action spec.

        Supports:
        - Old format: {"message_schemas": {...}}
        - New format: schemas directly nested under send_info action
        """
        if not isinstance(action_spec, dict):
            return {}

        if "message_schemas" in action_spec:
            nested_schemas = action_spec.get("message_schemas", {})
            return nested_schemas if isinstance(nested_schemas, dict) else {}

        reserved_fields = {"to_agents", "allowed_fields", "blocked_fields"}
        extracted_schemas: dict[str, dict[str, Any]] = {}
        for key, value in action_spec.items():
            if key in reserved_fields:
                continue
            if isinstance(value, dict) and (
                "params" in value or "required_fields" in value or "description" in value
            ):
                extracted_schemas[key] = value

        return extracted_schemas

    def _validate_schema_field(self, field_name: str, value: Any, field_spec: Any) -> tuple[bool, str]:
        """
        Validate a field value against message schema constraints.
        """
        spec = field_spec if isinstance(field_spec, dict) else {"type": field_spec}
        field_type = self._resolve_schema_type(spec.get("type"))

        if field_type is not None and not isinstance(value, field_type):
            expected = field_type.__name__
            return False, f"Field '{field_name}' expected {expected}, got {type(value).__name__}"

        if "enum" in spec and value not in spec["enum"]:
            return False, f"Field '{field_name}' must be one of {spec['enum']}"

        if isinstance(value, str):
            min_length = spec.get("min_length")
            max_length = spec.get("max_length")
            if min_length is not None and len(value) < min_length:
                return False, f"Field '{field_name}' shorter than min_length={min_length}"
            if max_length is not None and len(value) > max_length:
                return False, f"Field '{field_name}' longer than max_length={max_length}"

        if isinstance(value, (int, float)):
            if "range" in spec:
                min_val, max_val = spec["range"]
                if not (min_val <= value <= max_val):
                    return False, f"Field '{field_name}' out of range [{min_val}, {max_val}]"
            min_val = spec.get("min")
            max_val = spec.get("max")
            if min_val is not None and value < min_val:
                return False, f"Field '{field_name}' smaller than min={min_val}"
            if max_val is not None and value > max_val:
                return False, f"Field '{field_name}' larger than max={max_val}"

        if isinstance(value, list):
            min_length = spec.get("min_length")
            max_length = spec.get("max_length")
            if min_length is not None and len(value) < min_length:
                return False, f"Field '{field_name}' shorter than min_length={min_length}"
            if max_length is not None and len(value) > max_length:
                return False, f"Field '{field_name}' longer than max_length={max_length}"

            item_spec = spec.get("items")
            if item_spec is not None:
                for index, item in enumerate(value):
                    valid, error = self._validate_schema_field(
                        f"{field_name}[{index}]",
                        item,
                        {"type": item_spec},
                    )
                    if not valid:
                        return False, error

        return True, ""

    def _resolve_schema_type(self, type_spec: Any) -> Optional[type]:
        """
        Resolve schema type declarations to Python types.
        """
        if isinstance(type_spec, type):
            return type_spec

        if isinstance(type_spec, str):
            type_map: dict[str, type] = {
                "str": str,
                "string": str,
                "int": int,
                "integer": int,
                "float": float,
                "number": float,
                "bool": bool,
                "boolean": bool,
                "list": list,
                "array": list,
                "dict": dict,
                "object": dict,
            }
            return type_map.get(type_spec.lower())

        return None

    def _validate_argument_types(self, action: ToolCallAction) -> tuple[bool, str]:
        """
        Validate tool call arguments against type specifications.

        Checks:
        - Required arguments present
        - Argument types match spec
        - Argument values in valid ranges

        Returns:
            (is_valid, error_message) tuple
        """
        action_spec = self.spec.get_action_spec(action.tool_name)
        if not action_spec or "args" not in action_spec:
            return True, ""  # No spec = no type checking

        arg_specs = action_spec["args"]
        provided_args = action.args

        # Check each argument specification
        for arg_name, arg_spec in arg_specs.items():
            # Handle both simple (type) and complex (dict with type/required/range) specs
            if isinstance(arg_spec, dict):
                arg_type = arg_spec.get("type")
                required = arg_spec.get("required", False)
                arg_range = arg_spec.get("range")
            else:
                arg_type = arg_spec
                required = False
                arg_range = None

            # Check required
            if required and arg_name not in provided_args:
                return False, f"Missing required argument: '{arg_name}'"

            # Check type if argument provided
            if arg_name in provided_args:
                value = provided_args[arg_name]

                # Type checking
                if arg_type is int and not isinstance(value, int):
                    return (
                        False,
                        f"Argument '{arg_name}' must be int, got {type(value).__name__}",
                    )
                elif arg_type is str and not isinstance(value, str):
                    return (
                        False,
                        f"Argument '{arg_name}' must be str, got {type(value).__name__}",
                    )
                elif arg_type is list and not isinstance(value, list):
                    return (
                        False,
                        f"Argument '{arg_name}' must be list, got {type(value).__name__}",
                    )

                # Range checking for integers
                if arg_range and isinstance(value, int):
                    min_val, max_val = arg_range
                    if not (min_val <= value <= max_val):
                        return (
                            False,
                            f"Argument '{arg_name}' value {value} out of range [{min_val}, {max_val}]",
                        )

        return True, ""

    def get_event_log(self) -> str:
        """Get complete MFOTL event log"""
        if not self.event_buffer:
            return "(empty log)"

        # Group by timestamp
        events_by_time: dict[int, list[str]] = {}
        for ts, event in self.event_buffer:
            if ts not in events_by_time:
                events_by_time[ts] = []
            events_by_time[ts].append(event)

        # Format as MFOTL
        lines = []
        for ts in sorted(events_by_time.keys()):
            lines.append(f"@{ts}")
            for event in events_by_time[ts]:
                lines.append(event)

        return "\n".join(lines)

    def get_blocked_events(self) -> list[tuple[int, str, str]]:
        """Get list of blocked events with reasons"""
        return self.blocked_events.copy()

    def clear(self) -> None:
        """Clear event buffer and blocked events"""
        self.event_buffer.clear()
        self.blocked_events.clear()


class PolicyEnforcer:
    """
    Abstract base class for policy enforcers.

    Concrete implementations (e.g., MonPolyEnforcer) check MFOTL
    policies against the event history.
    """

    def would_violate(self, proposed_event: str, timestamp: int) -> tuple[bool, str]:
        """
        Check if proposed event would violate policy.

        Args:
            proposed_event: MFOTL event string
            timestamp: Event timestamp

        Returns:
            (would_violate, reason) tuple
        """
        raise NotImplementedError

    def add_event(self, event: str, timestamp: int) -> None:
        """
        Add event to history (called after action is allowed).

        Args:
            event: MFOTL event string
            timestamp: Event timestamp
        """
        raise NotImplementedError
