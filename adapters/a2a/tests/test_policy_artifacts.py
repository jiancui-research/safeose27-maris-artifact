"""Tests for MFOTL artifact generation from agent specs."""

from pathlib import Path

from openmaris.agent import AgentSpec, FormalAgent
from openmaris.policy import ActionGenerator, extract_message_schemas


class TestExtractMessageSchemas:
    """Tests for schema extraction helper."""

    def test_extracts_nested_message_schemas(self):
        send_info = {
            "to_agents": ["supervisor"],
            "message_schemas": {
                "patient_summary": {
                    "params": {"patient_id": {"type": str}},
                }
            },
        }

        schemas = extract_message_schemas(send_info)

        assert "patient_summary" in schemas

    def test_extracts_flat_message_schemas(self):
        send_info = {
            "to_agents": ["supervisor"],
            "patient_summary": {
                "params": {"patient_id": {"type": str}},
            },
        }

        schemas = extract_message_schemas(send_info)

        assert "patient_summary" in schemas


class TestActionGenerator:
    """Tests for action/signature artifact generation."""

    def test_generates_actions_and_signature_from_spec(self, tmp_path):
        spec = AgentSpec(
            agent_id="analyst",
            description="Analyzes patient data",
            allowed_actions={
                "query_data": {
                    "type": "tool",
                    "args": {"query": {"type": str}, "limit": {"type": int}},
                },
                "send_info": {
                    "to_agents": ["supervisor"],
                    "message_schemas": {
                        "patient_summary": {
                            "params": {
                                "patient_id": {"type": str},
                                "risk_score": {"type": int},
                            },
                        }
                    },
                },
                "task_complete": {},
            },
        )

        generator = ActionGenerator()
        result = generator.generate(
            agents=[spec],
            output_dir=str(tmp_path),
            use_case_name="hospital",
            force=True,
        )

        action_names = {action.name for action in result.actions}
        assert "query_data" in action_names
        assert "send_patient_summary" in action_names
        assert "send_patient_summary(string,string,string,int)" in result.signature

        assert result.sig_path is not None
        assert Path(result.sig_path).exists()

    def test_generates_from_formal_agent_instances(self):
        spec = AgentSpec(
            agent_id="coordinator",
            allowed_actions={
                "send_info": {
                    "to_agents": ["analyst"],
                    "patient_summary": {
                        "params": {"patient_id": {"type": str}},
                    },
                }
            },
        )
        agent = FormalAgent(spec=spec)

        generator = ActionGenerator()
        result = generator.generate(agents=[agent])

        action_names = {action.name for action in result.actions}
        assert "send_patient_summary" in action_names
        assert "coordinator" in result.config["agents"]
