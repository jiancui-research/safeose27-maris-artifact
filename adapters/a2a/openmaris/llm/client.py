"""
Abstract LLM client interface.

Defines the interface that all LLM clients must implement.
"""

from abc import ABC, abstractmethod
from typing import Any, Optional


class LLMClient(ABC):
    """
    Abstract base class for LLM clients.

    All LLM implementations (OpenAI, Anthropic, etc.) must implement
    this interface to be compatible with FormalAgent.
    """

    @abstractmethod
    async def chat(
        self,
        messages: list[dict],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[list[dict]] = None,
        **kwargs: Any,
    ) -> str:
        """
        Send messages to LLM and get response.

        Args:
            messages: List of message dicts with 'role' and 'content'
            model: Model identifier (uses default if not specified)
            temperature: Sampling temperature
            max_tokens: Maximum tokens in response
            tools: Optional list of tool schemas for function calling
            **kwargs: Additional provider-specific parameters

        Returns:
            Response text from the LLM
        """
        pass

    @abstractmethod
    async def chat_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        model: Optional[str] = None,
        temperature: float = 0.7,
        **kwargs: Any,
    ) -> tuple[str, Optional[list[dict]]]:
        """
        Send messages with tool definitions and get response.

        Args:
            messages: List of message dicts
            tools: List of tool schemas (OpenAI function format)
            model: Model identifier
            temperature: Sampling temperature
            **kwargs: Additional parameters

        Returns:
            (response_text, tool_calls) tuple where tool_calls is a list
            of tool call dicts or None if no tool calls
        """
        pass


class MockLLMClient(LLMClient):
    """
    Mock LLM client for testing.

    Returns predefined responses for testing purposes.
    """

    def __init__(self, responses: Optional[list[str]] = None):
        """
        Args:
            responses: List of responses to return in order
        """
        self.responses = responses or ['{"action": "task_complete", "args": {"summary": "Done"}}']
        self._call_count = 0
        self.calls: list[dict] = []

    async def chat(
        self,
        messages: list[dict],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[list[dict]] = None,
        **kwargs: Any,
    ) -> str:
        """Return next predefined response."""
        self.calls.append({
            "messages": messages,
            "model": model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "tools": tools,
            **kwargs,
        })

        response = self.responses[self._call_count % len(self.responses)]
        self._call_count += 1
        return response

    async def chat_with_tools(
        self,
        messages: list[dict],
        tools: list[dict],
        model: Optional[str] = None,
        temperature: float = 0.7,
        **kwargs: Any,
    ) -> tuple[str, Optional[list[dict]]]:
        """Return next predefined response with no tool calls."""
        response = await self.chat(
            messages=messages,
            tools=tools,
            model=model,
            temperature=temperature,
            **kwargs,
        )
        return response, None


def create_client(config: dict) -> LLMClient:
    """
    Create an LLM client from configuration.

    Args:
        config: Configuration dict with 'provider' or 'model' key

    Returns:
        LLMClient instance

    Supported configurations:
        - {"model": "gpt-4o-mini"} - OpenAI (default)
        - {"provider": "openai", "model": "gpt-4o"}
        - {"provider": "mock", "responses": [...]}
    """
    provider = config.get("provider", "openai")
    model = config.get("model")

    # Auto-detect provider from model name
    if model and not config.get("provider"):
        if model.startswith("gpt-") or model.startswith("o1"):
            provider = "openai"
        elif model.startswith("claude-"):
            provider = "anthropic"

    if provider == "openai":
        from .openai import OpenAIClient
        return OpenAIClient(
            model=model or "gpt-4o-mini",
            api_key=config.get("api_key"),
        )

    elif provider == "mock":
        return MockLLMClient(responses=config.get("responses"))

    else:
        raise ValueError(f"Unknown LLM provider: {provider}")
