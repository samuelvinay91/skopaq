"""Progressive interaction — adapts to interactive vs autonomous mode."""
from __future__ import annotations

from typing import Any, Callable


class ProgressiveInteraction:
    """Handles user prompts during discovery.

    In autonomous mode (CI/CD), always returns the default.
    In interactive mode, calls the callback for user input.
    """

    def __init__(
        self,
        mode: str = "autonomous",
        callback: Callable[[str, list[str], str], str] | None = None,
    ):
        self.mode = mode
        self._callback = callback

    def prompt_sync(
        self,
        question: str,
        options: list[str] | None = None,
        default: str = "",
    ) -> str:
        if self.mode == "autonomous":
            return default
        if self._callback:
            return self._callback(question, options or [], default)
        return default
