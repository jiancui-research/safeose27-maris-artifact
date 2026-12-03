"""
OpenAI LLM client implementation.
"""

import os
from typing import Any, Optional

from .client import LLMClient


class OpenAIClient(LLMClient):
    """
    OpenAI API client for chat completions.

    Supports GPT-4, GPT-4o, GPT-3.5-turbo, and other OpenAI models.
    """

    def __init__(
        self,
        model: str = "gpt-4o-mini",
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
    ):
        """
        Initialize OpenAI client.

        Args:
            model: Default model to use
            api_key: OpenAI API key (uses OPENAI_API_KEY env var if not provided)
            base_url: Optional custom base URL for API-compatible services
        """
        self.model = model
        self.api_key = api_key or os.environ.get("OPENAI_API_KEY")
        self.base_url = base_url

        if not self.api_key:
            raise ValueError(
                "OpenAI API key required. Set OPENAI_API_KEY environment variable "
                "or pass api_key parameter."
            )

        # Import openai here to make it optional
        try:
            from openai import AsyncOpenAI
        except ImportError:
            raise ImportError(
                "openai package required. Install with: pip install openai"
            )

        self._client = AsyncOpenAI(
            api_key=self.api_key,
            base_url=self.base_url,
        )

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
        Send messages to OpenAI and get response.

        Args:
            messages: List of message dicts with 'role' and 'content'
            model: Model identifier (uses default if not specified)
            temperature: Sampling temperature (0-2)
            max_tokens: Maximum tokens in response
            tools: Optional list of tool schemas
            **kwargs: Additional OpenAI parameters

        Returns:
            Response text from the model
        """
        request_kwargs: dict[str, Any] = {
            "model": model or self.model,
            "messages": messages,
            "temperature": temperature,
        }

        if max_tokens:
            request_kwargs["max_tokens"] = max_tokens

        if tools:
            request_kwargs["tools"] = tools

        # Add any extra kwargs
        request_kwargs.update(kwargs)

        response = await self._client.chat.completions.create(**request_kwargs)

        # Extract content from response
        message = response.choices[0].message

        if message.content:
            return message.content

        # Handle tool calls (return as JSON string for parsing)
        if message.tool_calls:
            import json
            tool_call = message.tool_calls[0]
            return json.dumps({
                "action": tool_call.function.name,
                "args": json.loads(tool_call.function.arguments),
            })

        return ""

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
            (response_text, tool_calls) tuple
        """
        response = await self._client.chat.completions.create(
            model=model or self.model,
            messages=messages,
            tools=tools,
            temperature=temperature,
            **kwargs,
        )

        message = response.choices[0].message
        content = message.content or ""

        tool_calls = None
        if message.tool_calls:
            import json
            tool_calls = [
                {
                    "id": tc.id,
                    "name": tc.function.name,
                    "arguments": json.loads(tc.function.arguments),
                }
                for tc in message.tool_calls
            ]

        return content, tool_calls
