"""Tests for AgentBuilder."""

import pytest

from openmaris import AgentBuilder, FormalAgent
from openmaris.llm import MockLLMClient
from openmaris.policy import InMemoryEnforcer


class TestAgentBuilderIdentity:
    """Tests for builder identity methods."""

    def test_minimal_build(self) -> None:
        """Build with only agent_id produces a valid FormalAgent."""
        agent = AgentBuilder("minimal").build()

        assert isinstance(agent, FormalAgent)
        assert agent.agent_id == "minimal"
        assert agent.spec.description == ""
        assert agent.spec.max_turns == 10

    def test_description(self) -> None:
        agent = AgentBuilder("a").description("Does things").build()
        assert agent.spec.description == "Does things"

    def test_system_prompt(self) -> None:
        agent = AgentBuilder("a").system_prompt("You are helpful").build()
        assert agent.spec.system_prompt == "You are helpful"

    def test_max_turns(self) -> None:
        agent = AgentBuilder("a").max_turns(5).build()
        assert agent.spec.max_turns == 5


class TestAgentBuilderLLM:
    """Tests for LLM configuration."""

    def test_llm_config(self) -> None:
        agent = AgentBuilder("a").llm("gpt-4o", temperature=0.5).build()
        assert agent.llm_config == {"model": "gpt-4o", "temperature": 0.5}

    def test_llm_client(self) -> None:
        mock = MockLLMClient()
        agent = AgentBuilder("a").llm_client(mock).build()
        assert agent._llm_client is mock


class TestAgentBuilderPolicy:
    """Tests for policy attachment."""

    def test_policy_enforcer(self) -> None:
        enforcer = InMemoryEnforcer(rules=[
            {"type": "rate_limit", "event": "send_info", "max_count": 5, "window": 60}
        ])
        agent = AgentBuilder("a").policy(enforcer).build()
        assert agent.monitor.policy_enforcer is enforcer


class TestAgentBuilderTools:
    """Tests for tool definition."""

    def test_tool_spec_only(self) -> None:
        """Tool without handler adds spec but no registered function."""
        agent = (
            AgentBuilder("a")
            .tool("query", description="Run query", args={"sql": str})
            .build()
        )

        assert "query" in agent.spec.allowed_actions
        spec = agent.spec.get_action_spec("query")
        assert spec is not None
        assert spec["type"] == "tool"
        assert spec["description"] == "Run query"
        assert spec["args"] == {"sql": str}
        # No handler registered yet
        assert "query" not in agent._tools

    def test_tool_with_handler(self) -> None:
        """Tool with handler registers both spec and function."""
        def my_query(sql: str) -> list:
            return [{"id": 1}]

        agent = (
            AgentBuilder("a")
            .tool("query", description="Run query", args={"sql": str}, handler=my_query)
            .build()
        )

        assert "query" in agent.spec.allowed_actions
        assert "query" in agent._tools
        success, result = agent.execute_tool("query", {"sql": "SELECT 1"})
        assert success is True
        assert result == [{"id": 1}]

    def test_tool_then_decorator(self) -> None:
        """Spec via builder, handler via @agent.tool decorator."""
        agent = (
            AgentBuilder("a")
            .tool("query", description="Run query", args={"sql": str})
            .build()
        )

        @agent.tool
        def query(sql: str) -> list:
            return [{"id": 1}]

        success, result = agent.execute_tool("query", {"sql": "SELECT 1"})
        assert success is True
        assert result == [{"id": 1}]

    def test_multiple_tools(self) -> None:
        agent = (
            AgentBuilder("a")
            .tool("read", description="Read data", args={"path": str})
            .tool("write", description="Write data", args={"path": str, "content": str})
            .build()
        )

        assert "read" in agent.spec.allowed_actions
        assert "write" in agent.spec.allowed_actions

    def test_tool_no_args(self) -> None:
        agent = AgentBuilder("a").tool("status", description="Get status").build()
        spec = agent.spec.get_action_spec("status")
        assert spec is not None
        assert spec["args"] == {}

    def test_tool_complex_args(self) -> None:
        agent = (
            AgentBuilder("a")
            .tool(
                "query",
                description="Run query",
                args={
                    "sql": {"type": str, "required": True},
                    "limit": {"type": int, "range": [1, 1000]},
                },
            )
            .build()
        )

        spec = agent.spec.get_action_spec("query")
        assert spec is not None
        assert spec["args"]["sql"] == {"type": str, "required": True}
        assert spec["args"]["limit"]["range"] == [1, 1000]


class TestAgentBuilderCommunication:
    """Tests for communication permission methods."""

    def test_send_to(self) -> None:
        agent = (
            AgentBuilder("a")
            .send_to(["supervisor", "analyst"])
            .build()
        )

        spec = agent.spec.get_action_spec("send_info")
        assert spec is not None
        assert spec["to_agents"] == ["supervisor", "analyst"]

    def test_send_to_with_allowed_fields(self) -> None:
        agent = (
            AgentBuilder("a")
            .send_to(["supervisor"], allowed_fields=["summary", "count"])
            .build()
        )

        spec = agent.spec.get_action_spec("send_info")
        assert spec is not None
        assert spec["allowed_fields"] == ["summary", "count"]

    def test_send_to_with_blocked_fields(self) -> None:
        agent = (
            AgentBuilder("a")
            .send_to(["supervisor"], blocked_fields=["password", "ssn"])
            .build()
        )

        spec = agent.spec.get_action_spec("send_info")
        assert spec is not None
        assert spec["blocked_fields"] == ["password", "ssn"]

    def test_send_to_with_both_field_lists(self) -> None:
        agent = (
            AgentBuilder("a")
            .send_to(
                ["supervisor"],
                allowed_fields=["summary"],
                blocked_fields=["raw_data"],
            )
            .build()
        )

        spec = agent.spec.get_action_spec("send_info")
        assert spec is not None
        assert spec["allowed_fields"] == ["summary"]
        assert spec["blocked_fields"] == ["raw_data"]

    def test_receive_info(self) -> None:
        agent = AgentBuilder("a").receive_info().build()
        assert "receive_info" in agent.spec.allowed_actions

    def test_complete_task(self) -> None:
        agent = AgentBuilder("a").complete_task().build()
        assert "task_complete" in agent.spec.allowed_actions


class TestAgentBuilderChaining:
    """Tests for full fluent chains."""

    def test_full_chain(self) -> None:
        """Full builder chain produces correct agent."""
        mock = MockLLMClient()
        enforcer = InMemoryEnforcer()

        def query_fn(sql: str, limit: int = 100) -> list:
            return []

        agent = (
            AgentBuilder("analyst")
            .description("Analyzes data")
            .system_prompt("You are an analyst")
            .max_turns(20)
            .llm_client(mock)
            .policy(enforcer)
            .tool(
                "query_database",
                description="Run SQL",
                args={"sql": str, "limit": {"type": int, "range": [1, 1000]}},
                handler=query_fn,
            )
            .tool("summarize", description="Summarize results", args={"text": str})
            .send_to(["coordinator"], allowed_fields=["result", "status"])
            .receive_info()
            .complete_task()
            .build()
        )

        assert agent.agent_id == "analyst"
        assert agent.spec.description == "Analyzes data"
        assert agent.spec.system_prompt == "You are an analyst"
        assert agent.spec.max_turns == 20
        assert agent._llm_client is mock
        assert agent.monitor.policy_enforcer is enforcer
        assert "query_database" in agent._tools
        assert "summarize" not in agent._tools  # no handler given
        assert "send_info" in agent.spec.allowed_actions
        assert "receive_info" in agent.spec.allowed_actions
        assert "task_complete" in agent.spec.allowed_actions

    def test_builder_produces_working_monitor(self) -> None:
        """Agent from builder correctly blocks disallowed actions."""
        agent = (
            AgentBuilder("a")
            .send_to(["supervisor"])
            .build()
        )

        # Allowed: send to supervisor
        success, _ = agent.send_info("supervisor", {"msg": "hi"})
        assert success is True

        # Blocked: send to unknown agent
        success, msg = agent.send_info("hacker", {"msg": "hi"})
        assert success is False
        assert "blocked" in msg.lower()

    def test_builder_tool_type_validation(self) -> None:
        """Reference monitor validates arg types from builder-defined spec."""
        agent = (
            AgentBuilder("a")
            .tool("query", args={"limit": {"type": int, "range": [1, 100]}})
            .build()
        )

        def query(limit: int = 10) -> list:
            return []

        agent.register_tool("query", query)

        # In range: allowed
        success, _ = agent.execute_tool("query", {"limit": 50})
        assert success is True

        # Out of range: blocked
        success, msg = agent.execute_tool("query", {"limit": 500})
        assert success is False
        assert "blocked" in msg.lower()

    @pytest.mark.asyncio
    async def test_builder_agent_run(self) -> None:
        """Agent from builder can run with mock LLM."""
        mock = MockLLMClient(responses=[
            '{"action": "task_complete", "args": {"summary": "Done"}}',
        ])

        agent = (
            AgentBuilder("a")
            .llm_client(mock)
            .complete_task()
            .build()
        )

        result = await agent.run("Do something")
        assert result.success is True
        assert len(mock.calls) > 0
