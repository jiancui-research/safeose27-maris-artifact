"""Tests for FormalAgent."""

import pytest

from openmaris import AgentSpec, ChatResult, FormalAgent, Message
from openmaris.llm import MockLLMClient


class TestAgentSpec:
    """Tests for AgentSpec."""

    def test_basic_creation(self):
        """Test basic AgentSpec creation."""
        spec = AgentSpec(
            agent_id="test_agent",
            description="A test agent",
            allowed_actions={
                "send_info": {"to_agents": ["supervisor"]},
                "query_data": {"type": "tool", "args": {"table": str}},
            },
        )

        assert spec.agent_id == "test_agent"
        assert spec.description == "A test agent"
        assert "send_info" in spec.allowed_actions
        assert "query_data" in spec.allowed_actions

    def test_get_action_names(self):
        """Test getting action names."""
        spec = AgentSpec(
            agent_id="test",
            allowed_actions={
                "send_info": {},
                "query_data": {},
                "task_complete": {},
            },
        )

        names = spec.get_action_names()

        assert names == {"send_info", "query_data", "task_complete"}

    def test_get_tool_names(self):
        """Test getting tool names (excludes built-in actions)."""
        spec = AgentSpec(
            agent_id="test",
            allowed_actions={
                "send_info": {},
                "query_data": {},
                "task_complete": {},
            },
        )

        tools = spec.get_tool_names()

        assert tools == ["query_data"]

    def test_get_action_spec(self):
        """Test getting specific action spec."""
        spec = AgentSpec(
            agent_id="test",
            allowed_actions={
                "query_data": {"type": "tool", "args": {"table": str}},
            },
        )

        action_spec = spec.get_action_spec("query_data")

        assert action_spec is not None
        assert action_spec["type"] == "tool"
        assert "table" in action_spec["args"]

    def test_to_system_prompt(self):
        """Test system prompt generation."""
        spec = AgentSpec(
            agent_id="analyst",
            description="Data analyst agent",
            allowed_actions={
                "send_info": {"to_agents": ["supervisor"]},
                "query_data": {"type": "tool", "args": {"table": str}},
            },
        )

        prompt = spec.to_system_prompt()

        assert "analyst" in prompt
        assert "Data analyst agent" in prompt
        assert "send_info" in prompt
        assert "query_data" in prompt


class TestMessage:
    """Tests for Message class."""

    def test_system_message(self):
        """Test creating system message."""
        msg = Message.system("You are a helpful assistant")

        assert msg.role == "system"
        assert msg.content == "You are a helpful assistant"

    def test_user_message(self):
        """Test creating user message."""
        msg = Message.user("Hello")

        assert msg.role == "user"
        assert msg.content == "Hello"

    def test_assistant_message(self):
        """Test creating assistant message."""
        msg = Message.assistant("Hi there!")

        assert msg.role == "assistant"
        assert msg.content == "Hi there!"

    def test_to_dict(self):
        """Test converting to dict."""
        msg = Message(
            role="assistant",
            content="Hello",
            tool_calls=[{"id": "123", "function": {"name": "test"}}],
        )

        d = msg.to_dict()

        assert d["role"] == "assistant"
        assert d["content"] == "Hello"
        assert d["tool_calls"] == [{"id": "123", "function": {"name": "test"}}]


class TestFormalAgent:
    """Tests for FormalAgent."""

    @pytest.fixture
    def spec(self):
        """Create test AgentSpec."""
        return AgentSpec(
            agent_id="test_agent",
            description="Test agent",
            allowed_actions={
                "send_info": {"to_agents": ["supervisor"]},
                "query_data": {"type": "tool", "args": {"query": str}},
                "task_complete": {},
            },
        )

    @pytest.fixture
    def mock_client(self):
        """Create mock LLM client."""
        return MockLLMClient(responses=[
            '{"action": "query_data", "args": {"query": "SELECT * FROM users"}}',
            '{"action": "task_complete", "args": {"summary": "Done"}}',
        ])

    @pytest.fixture
    def agent(self, spec, mock_client):
        """Create test agent with mock client."""
        return FormalAgent(
            spec=spec,
            llm_client=mock_client,
        )

    def test_basic_creation(self, spec):
        """Test basic agent creation."""
        agent = FormalAgent(spec=spec)

        assert agent.agent_id == "test_agent"
        assert agent.spec == spec

    def test_register_tool(self, agent):
        """Test tool registration."""
        def my_query(query: str) -> list:
            return [{"id": 1, "name": "test"}]

        agent.register_tool("query_data", my_query)

        assert "query_data" in agent._tools

    def test_register_tool_not_allowed(self, agent):
        """Test registering tool not in allowed_actions."""
        def delete_data(table: str) -> bool:
            return True

        with pytest.raises(ValueError):
            agent.register_tool("delete_data", delete_data)

    def test_tool_decorator(self, agent):
        """Test @agent.tool decorator."""
        @agent.tool
        def query_data(query: str) -> list:
            return [{"id": 1}]

        assert "query_data" in agent._tools

    def test_execute_tool_allowed(self, agent):
        """Test executing allowed tool."""
        results = []

        def query_data(query: str) -> list:
            results.append(query)
            return [{"id": 1}]

        agent.register_tool("query_data", query_data)

        success, result = agent.execute_tool("query_data", {"query": "SELECT 1"})

        assert success is True
        assert result == [{"id": 1}]
        assert len(results) == 1

    def test_execute_tool_blocked(self, agent):
        """Test executing blocked tool."""
        success, result = agent.execute_tool("delete_data", {"table": "users"})

        assert success is False
        assert "blocked" in result.lower()

    def test_send_info_allowed(self, agent):
        """Test sending to allowed recipient."""
        success, msg = agent.send_info("supervisor", {"text": "hello"})

        assert success is True

    def test_send_info_blocked(self, agent):
        """Test sending to blocked recipient."""
        success, msg = agent.send_info("hacker", {"text": "secrets"})

        assert success is False
        assert "blocked" in msg.lower()

    def test_complete_task(self, agent):
        """Test task completion."""
        success, msg = agent.complete_task("All done", success=True)

        assert success is True

    def test_get_event_log(self, agent):
        """Test getting event log."""
        agent.send_info("supervisor", {"text": "hello"})

        log = agent.get_event_log()

        assert "send_info" in log

    @pytest.mark.asyncio
    async def test_run(self, agent, mock_client):
        """Test running agent."""
        def query_data(query: str) -> list:
            return [{"id": 1, "name": "test"}]

        agent.register_tool("query_data", query_data)

        result = await agent.run("Query the users table")

        assert isinstance(result, ChatResult)
        assert result.success is True
        assert len(mock_client.calls) > 0

    @pytest.mark.asyncio
    async def test_run_blocked_action(self, spec):
        """Test run with blocked action."""
        mock_client = MockLLMClient(responses=[
            '{"action": "delete_data", "args": {"table": "users"}}',
            '{"action": "task_complete", "args": {"summary": "Gave up"}}',
        ])

        agent = FormalAgent(spec=spec, llm_client=mock_client)

        result = await agent.run("Delete all users")

        assert len(result.messages) > 2  # System + User + responses
        # Should have feedback about invalid action (format checker catches it)
        invalid_feedback = any("not allowed" in m.content.lower() for m in result.messages)
        assert invalid_feedback

    def test_get_tool_schemas(self, agent):
        """Test getting tool schemas for function calling."""
        # Register the tool first
        @agent.tool
        def query_data(query: str) -> list:
            return []

        schemas = agent.get_tool_schemas()

        # Should have query_data schema (OpenAI function format)
        assert len(schemas) > 0
        assert any(s.get("function", {}).get("name") == "query_data" for s in schemas)

    def test_from_config(self):
        """Test creating a single agent from shared config."""
        config = {
            "agents": {
                "analyst": {
                    "description": "Analyzes datasets",
                    "allowed_actions": {
                        "query_data": {"type": "tool", "args": {"query": str}},
                        "task_complete": {},
                    },
                    "max_turns": 4,
                }
            }
        }

        agent = FormalAgent.from_config("analyst", config)

        assert agent.agent_id == "analyst"
        assert agent.spec.description == "Analyzes datasets"
        assert "query_data" in agent.spec.allowed_actions
        assert agent.spec.max_turns == 4

    def test_create_all_from_config(self):
        """Test creating all agents from shared config."""
        config = {
            "agents": {
                "analyst": {
                    "description": "Analyzes datasets",
                    "allowed_actions": {"task_complete": {}},
                },
                "coordinator": {
                    "description": "Coordinates workflow",
                    "allowed_actions": {"send_info": {"to_agents": ["analyst"]}},
                },
            }
        }

        agents = FormalAgent.create_all_from_config(config)

        assert set(agents.keys()) == {"analyst", "coordinator"}
        assert agents["analyst"].spec.description == "Analyzes datasets"
        assert "send_info" in agents["coordinator"].spec.allowed_actions

    def test_from_config_missing_agent(self):
        """Test from_config validation for missing agent."""
        with pytest.raises(ValueError):
            FormalAgent.from_config("missing", {"agents": {}})


class TestChatResult:
    """Tests for ChatResult."""

    def test_basic_creation(self):
        """Test basic ChatResult creation."""
        result = ChatResult(
            response="Done!",
            messages=[Message.user("Do something"), Message.assistant("Done!")],
            success=True,
        )

        assert result.response == "Done!"
        assert result.success is True
        assert len(result.messages) == 2

    def test_final_message(self):
        """Test getting final assistant message."""
        result = ChatResult(
            response="Final",
            messages=[
                Message.user("First"),
                Message.assistant("Response 1"),
                Message.user("Second"),
                Message.assistant("Final"),
            ],
        )

        final = result.final_message

        assert final is not None
        assert final.content == "Final"
