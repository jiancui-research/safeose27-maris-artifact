"""Tests for action types."""

from openmaris.action import (
    ReceiveInfoAction,
    SendInfoAction,
    TaskCompleteAction,
    ToolCallAction,
)


class TestSendInfoAction:
    """Tests for SendInfoAction."""

    def test_basic_creation(self):
        """Test basic SendInfoAction creation."""
        action = SendInfoAction(
            agent_id="agent1",
            timestamp=1000,
            to_agent="agent2",
            info_type="message",
            info={"text": "hello"},
        )

        assert action.agent_id == "agent1"
        assert action.to_agent == "agent2"
        assert action.info_type == "message"
        assert action.info == {"text": "hello"}
        assert action.action_type == "send_info"

    def test_to_mfotl(self):
        """Test MFOTL transformation."""
        action = SendInfoAction(
            agent_id="agent1",
            timestamp=1000,
            to_agent="agent2",
            info_type="message",
            info={"text": "hello"},
        )

        mfotl = action.to_mfotl()
        assert len(mfotl) == 1
        assert mfotl[0].startswith('send_info("agent1","agent2","message",')

    def test_to_mfotl_typed_message_predicate(self):
        """Test typed predicate generation when message_type is provided."""
        action = SendInfoAction(
            agent_id="agent1",
            timestamp=1000,
            to_agent="agent2",
            info={
                "message_type": "patient_summary",
                "patient_id": "p-001",
                "risk_score": 88,
            },
        )

        mfotl = action.to_mfotl()

        assert len(mfotl) == 2
        assert mfotl[0].startswith('send_info("agent1","agent2","message",')
        assert mfotl[1] == 'send_patient_summary("agent1","agent2","p-001",88)'

    def test_mfotl_escaping(self):
        """Test string escaping in MFOTL output."""
        action = SendInfoAction(
            agent_id="agent1",
            timestamp=1000,
            to_agent="agent2",
            info={"text": 'hello "world"'},
        )

        mfotl = action.to_mfotl()[0]
        assert '\\"' in mfotl  # Escaped quotes


class TestToolCallAction:
    """Tests for ToolCallAction."""

    def test_basic_creation(self):
        """Test basic ToolCallAction creation."""
        action = ToolCallAction(
            agent_id="agent1",
            timestamp=1000,
            tool_name="query_data",
            args={"table": "users"},
        )

        assert action.agent_id == "agent1"
        assert action.tool_name == "query_data"
        assert action.args == {"table": "users"}
        assert action.action_type == "query_data"

    def test_to_mfotl(self):
        """Test MFOTL transformation."""
        action = ToolCallAction(
            agent_id="agent1",
            timestamp=1000,
            tool_name="query_data",
            args={"table": "users"},
        )

        mfotl = action.to_mfotl()
        assert len(mfotl) == 1
        assert mfotl[0] == 'query_data("agent1","users")'

    def test_to_mfotl_multiple_args(self):
        """Test MFOTL with multiple arguments."""
        action = ToolCallAction(
            agent_id="agent1",
            timestamp=1000,
            tool_name="query_data",
            args={"table": "users", "limit": 10},
        )

        mfotl = action.to_mfotl()[0]
        assert '"users"' in mfotl
        assert "10" in mfotl

    def test_to_mfotl_no_args(self):
        """Test MFOTL with no arguments."""
        action = ToolCallAction(
            agent_id="agent1",
            timestamp=1000,
            tool_name="get_time",
            args={},
        )

        mfotl = action.to_mfotl()
        assert mfotl[0] == 'get_time("agent1",)'


class TestTaskCompleteAction:
    """Tests for TaskCompleteAction."""

    def test_basic_creation(self):
        """Test basic TaskCompleteAction creation."""
        action = TaskCompleteAction(
            agent_id="agent1",
            timestamp=1000,
            summary="Task done",
            success=True,
        )

        assert action.agent_id == "agent1"
        assert action.summary == "Task done"
        assert action.success is True
        assert action.action_type == "task_complete"

    def test_to_mfotl(self):
        """Test MFOTL transformation."""
        action = TaskCompleteAction(
            agent_id="agent1",
            timestamp=1000,
            summary="Task done",
            success=True,
        )

        mfotl = action.to_mfotl()
        assert len(mfotl) == 1
        assert mfotl[0] == 'task_complete("agent1","Task done",true)'

    def test_to_mfotl_failure(self):
        """Test MFOTL with failure."""
        action = TaskCompleteAction(
            agent_id="agent1",
            timestamp=1000,
            summary="Task failed",
            success=False,
        )

        mfotl = action.to_mfotl()[0]
        assert "false" in mfotl


class TestReceiveInfoAction:
    """Tests for ReceiveInfoAction."""

    def test_basic_creation(self):
        """Test basic ReceiveInfoAction creation."""
        action = ReceiveInfoAction(
            agent_id="agent2",
            timestamp=1000,
            from_agent="agent1",
            info_type="message",
            info={"text": "hello"},
        )

        assert action.agent_id == "agent2"
        assert action.from_agent == "agent1"
        assert action.action_type == "receive_info"

    def test_to_mfotl(self):
        """Test MFOTL transformation."""
        action = ReceiveInfoAction(
            agent_id="agent2",
            timestamp=1000,
            from_agent="agent1",
            info={"text": "hello"},
        )

        mfotl = action.to_mfotl()
        assert len(mfotl) == 1
        assert mfotl[0].startswith('receive_info("agent2","agent1",')
