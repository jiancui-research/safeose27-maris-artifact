"""Tests for policy enforcement."""

from openmaris.agent import AgentSpec
from openmaris.policy import InMemoryEnforcer, MFOTLPolicy, generate_signature, parse_signature
from openmaris.policy.mfotl import Predicate


class TestPredicate:
    """Tests for Predicate class."""

    def test_basic_creation(self):
        """Test basic predicate creation."""
        pred = Predicate(name="send_info", arg_types=["string", "string"])

        assert pred.name == "send_info"
        assert pred.arg_types == ["string", "string"]

    def test_to_signature(self):
        """Test signature line generation."""
        pred = Predicate(name="send_info", arg_types=["string", "string", "string"])

        sig = pred.to_signature()

        assert sig == "send_info(string,string,string)"

    def test_from_signature(self):
        """Test parsing from signature line."""
        pred = Predicate.from_signature("query_data(string,int)")

        assert pred.name == "query_data"
        assert pred.arg_types == ["string", "int"]

    def test_from_signature_no_args(self):
        """Test parsing predicate with no arguments."""
        pred = Predicate.from_signature("heartbeat()")

        assert pred.name == "heartbeat"
        assert pred.arg_types == []


class TestMFOTLPolicy:
    """Tests for MFOTLPolicy class."""

    def test_basic_creation(self):
        """Test basic policy creation."""
        policy = MFOTLPolicy("""
            ALWAYS (
                send_info(agent, recipient, type, data)
                IMPLIES
                ONCE[0,300] query_data(agent, table)
            )
        """)

        assert "ALWAYS" in policy.formula
        assert "send_info" in policy.formula

    def test_comment_removal(self):
        """Test comment removal from formula."""
        policy = MFOTLPolicy("""
            # This is a comment
            ALWAYS (
                send_info(agent, recipient, type, data)  # inline comment
            )
        """)

        assert "#" not in policy.formula

    def test_predicate_extraction(self):
        """Test automatic predicate extraction."""
        policy = MFOTLPolicy("""
            ALWAYS (
                send_info(agent, recipient, type, data)
                IMPLIES
                ONCE query_data(agent, table)
            )
        """)

        pred_names = {p.name for p in policy.predicates}

        assert "send_info" in pred_names
        assert "query_data" in pred_names
        assert "ALWAYS" not in pred_names  # Keywords excluded
        assert "IMPLIES" not in pred_names

    def test_get_signature(self):
        """Test signature generation."""
        policy = MFOTLPolicy("""
            send_info(agent, recipient)
        """)

        sig = policy.get_signature()

        assert "send_info" in sig

    def test_validate_valid(self):
        """Test validation of valid policy."""
        policy = MFOTLPolicy("""
            ALWAYS (send_info(a, b) IMPLIES ONCE query(a))
        """)

        valid, msg = policy.validate()

        assert valid is True

    def test_validate_empty(self):
        """Test validation of empty formula."""
        policy = MFOTLPolicy("")

        valid, msg = policy.validate()

        assert valid is False
        assert "Empty" in msg

    def test_validate_unbalanced_parens(self):
        """Test validation of unbalanced parentheses."""
        policy = MFOTLPolicy("ALWAYS (send_info(a, b)")

        valid, msg = policy.validate()

        assert valid is False
        assert "parentheses" in msg.lower()


class TestParseSignature:
    """Tests for signature parsing."""

    def test_basic_parse(self):
        """Test basic signature parsing."""
        sig_text = """
            send_info(string,string,string,string)
            query_data(string,string)
        """

        predicates = parse_signature(sig_text)

        assert len(predicates) == 2
        assert predicates[0].name == "send_info"
        assert len(predicates[0].arg_types) == 4

    def test_parse_with_comments(self):
        """Test parsing signature with comments."""
        sig_text = """
            # Event predicates
            send_info(string,string)
            # Query events
            query_data(string)
        """

        predicates = parse_signature(sig_text)

        assert len(predicates) == 2


class TestGenerateSignature:
    """Tests for signature generation."""

    def test_basic_generate(self):
        """Test basic signature generation."""
        predicates = [
            Predicate("send_info", ["string", "string"]),
            Predicate("query_data", ["string"]),
        ]

        sig = generate_signature(predicates)

        assert "send_info(string,string)" in sig
        assert "query_data(string)" in sig


class TestInMemoryEnforcer:
    """Tests for InMemoryEnforcer."""

    def test_basic_creation(self):
        """Test basic enforcer creation."""
        enforcer = InMemoryEnforcer()

        assert enforcer.rules == []
        assert enforcer.event_history == []

    def test_no_rules_allows_all(self):
        """Test that no rules allows all events."""
        enforcer = InMemoryEnforcer()

        violates, reason = enforcer.would_violate('send_info("a","b")', 1000)

        assert violates is False

    def test_requires_predecessor_violation(self):
        """Test requires_predecessor rule violation."""
        enforcer = InMemoryEnforcer(rules=[
            {
                "type": "requires_predecessor",
                "event": "send_info",
                "predecessor": "query_data",
                "window": 300,
            }
        ])

        violates, reason = enforcer.would_violate('send_info("a","b")', 1000)

        assert violates is True
        assert "query_data" in reason

    def test_requires_predecessor_satisfied(self):
        """Test requires_predecessor rule satisfied."""
        enforcer = InMemoryEnforcer(rules=[
            {
                "type": "requires_predecessor",
                "event": "send_info",
                "predecessor": "query_data",
                "window": 300,
            }
        ])

        # Add predecessor event
        enforcer.add_event('query_data("a","table")', 900)

        violates, reason = enforcer.would_violate('send_info("a","b")', 1000)

        assert violates is False

    def test_requires_predecessor_expired(self):
        """Test requires_predecessor rule with expired predecessor."""
        enforcer = InMemoryEnforcer(rules=[
            {
                "type": "requires_predecessor",
                "event": "send_info",
                "predecessor": "query_data",
                "window": 300,
            }
        ])

        # Add old predecessor event
        enforcer.add_event('query_data("a","table")', 500)

        violates, reason = enforcer.would_violate('send_info("a","b")', 1000)

        assert violates is True  # 500 is outside 300s window from 1000

    def test_rate_limit_under(self):
        """Test rate limit under threshold."""
        enforcer = InMemoryEnforcer(rules=[
            {
                "type": "rate_limit",
                "event": "send_info",
                "max_count": 3,
                "window": 60,
            }
        ])

        # Add 2 events
        enforcer.add_event('send_info("a","b")', 950)
        enforcer.add_event('send_info("a","c")', 960)

        violates, reason = enforcer.would_violate('send_info("a","d")', 1000)

        assert violates is False

    def test_rate_limit_exceeded(self):
        """Test rate limit exceeded."""
        enforcer = InMemoryEnforcer(rules=[
            {
                "type": "rate_limit",
                "event": "send_info",
                "max_count": 3,
                "window": 60,
            }
        ])

        # Add 3 events
        enforcer.add_event('send_info("a","b")', 950)
        enforcer.add_event('send_info("a","c")', 960)
        enforcer.add_event('send_info("a","d")', 970)

        violates, reason = enforcer.would_violate('send_info("a","e")', 1000)

        assert violates is True
        assert "Rate limit" in reason

    def test_add_event(self):
        """Test adding events to history."""
        enforcer = InMemoryEnforcer()

        enforcer.add_event('query_data("a","users")', 1000)
        enforcer.add_event('send_info("a","b")', 1001)

        assert len(enforcer.event_history) == 2

    def test_history_pruning(self):
        """Test old events are pruned."""
        enforcer = InMemoryEnforcer()

        # Add old event
        enforcer.add_event('old_event("a")', 1000)

        # Add new event much later (>1 hour)
        enforcer.add_event('new_event("b")', 5000)

        # Old event should be pruned
        assert len(enforcer.event_history) == 1
        assert 'new_event' in enforcer.event_history[0][1]

    def test_clear(self):
        """Test clearing history."""
        enforcer = InMemoryEnforcer()
        enforcer.add_event('test("a")', 1000)

        enforcer.clear()

        assert len(enforcer.event_history) == 0


class TestGenerateSignatureFromSpec:
    """Tests for generate_signature_from_spec."""

    def test_tool_actions(self):
        """Test signature generation from tool actions."""
        spec = AgentSpec(
            agent_id="analyst",
            allowed_actions={
                "query_patients": {
                    "type": "tool",
                    "args": {"condition": str, "limit": {"type": int, "range": [1, 100]}},
                },
            },
        )

        from openmaris.policy import generate_signature_from_spec
        predicates = generate_signature_from_spec(spec)

        pred_names = {p.name for p in predicates}
        assert "query_patients" in pred_names

        qp = next(p for p in predicates if p.name == "query_patients")
        # agent + condition(str) + limit(int)
        assert qp.arg_types == ["string", "string", "int"]

    def test_send_info_included(self):
        """Test that send_info generates a predicate."""
        spec = AgentSpec(
            agent_id="analyst",
            allowed_actions={
                "send_info": {"to_agents": ["supervisor"]},
            },
        )

        from openmaris.policy import generate_signature_from_spec
        predicates = generate_signature_from_spec(spec)

        pred_names = {p.name for p in predicates}
        assert "send_info" in pred_names

    def test_task_complete_included(self):
        """Test that task_complete generates a predicate."""
        spec = AgentSpec(
            agent_id="analyst",
            allowed_actions={"task_complete": {}},
        )

        from openmaris.policy import generate_signature_from_spec
        predicates = generate_signature_from_spec(spec)

        pred_names = {p.name for p in predicates}
        assert "task_complete" in pred_names

    def test_empty_spec(self):
        """Test with empty allowed_actions."""
        spec = AgentSpec(agent_id="empty")

        from openmaris.policy import generate_signature_from_spec
        predicates = generate_signature_from_spec(spec)

        assert predicates == []

    def test_mixed_actions(self):
        """Test spec with tools + send_info + task_complete."""
        spec = AgentSpec(
            agent_id="analyst",
            allowed_actions={
                "query_patients": {"type": "tool", "args": {"condition": str}},
                "export_records": {"type": "tool", "args": {"format": str, "limit": {"type": int}}},
                "send_info": {"to_agents": ["supervisor"]},
                "task_complete": {},
            },
        )

        from openmaris.policy import generate_signature_from_spec
        predicates = generate_signature_from_spec(spec)

        pred_names = {p.name for p in predicates}
        assert pred_names == {"query_patients", "export_records", "send_info", "task_complete"}
