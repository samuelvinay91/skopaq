"""API Tester Agent — executes HTTP-based API tests with assertions and variable chaining.

This agent:
- Executes HTTP requests (GET, POST, PUT, DELETE, PATCH)
- Validates status codes, response bodies, headers, and timing
- Supports variable extraction from responses via simple JSONPath
- Chains requests using extracted variables (``{{var}}`` substitution)
"""

from __future__ import annotations

import json
import time
from typing import Any

import httpx

from src.agents.base import BaseAgent
from src.storage.models import TestAssertion, TestResult, TestSpec, TestStatus, TestStep


class APITesterAgent(BaseAgent):
    """Agent that executes API test specifications against live endpoints.

    Usage::

        agent = APITesterAgent()
        spec = TestSpec(
            name="Create user",
            steps=[TestStep(action="post", target="/api/users", value='{"name":"Ada"}')],
            assertions=[TestAssertion(type="status_code", expected="201")],
        )
        result = await agent.run_test(spec, base_url="http://localhost:3000")
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        auth_token: str | None = None,
        timeout: float = 30.0,
    ):
        super().__init__(api_key=api_key, model=model)
        self._auth_token: str | None = auth_token
        self._timeout: float = timeout
        self._variables: dict[str, Any] = {}

    # ------------------------------------------------------------------
    # BaseAgent interface
    # ------------------------------------------------------------------

    def _get_system_prompt(self) -> str:
        return (
            "You are an expert API tester. Analyze API responses and validate them "
            "against expected behavior. When asked to analyze an API response:\n"
            "1. Check if status code is appropriate\n"
            "2. Validate response body structure\n"
            "3. Identify any error messages or unexpected values\n"
        )

    async def execute(self, state: dict) -> dict:
        """Execute API tests found in *state*.

        Expected state keys:
            ``test_specs``: list of ``TestSpec`` (or dicts) to run.
            ``app_url``: base URL for relative targets.

        Updated state keys:
            ``test_results``: list of ``TestResult`` objects.
        """
        specs: list[TestSpec | dict] = state.get("test_specs", [])
        base_url: str = state.get("app_url", "")

        results: list[TestResult] = []
        for spec_data in specs:
            if isinstance(spec_data, dict):
                # Keep raw dicts so API-specific keys (expected_status, extract,
                # headers, body) are not stripped by TestStep.from_dict().
                result = await self._run_test_from_dict(spec_data, base_url=base_url)
            else:
                result = await self.run_test(spec_data, base_url=base_url)
            results.append(result)

        state["test_results"] = results
        return state

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def run_test(self, spec: TestSpec, *, base_url: str = "") -> TestResult:
        """Run a single API test specification and return the result.

        Args:
            spec: The test specification describing steps and assertions.
            base_url: Base URL prepended to relative step targets.

        Returns:
            A ``TestResult`` with PASSED, FAILED, or error status.

        Note:
            ``TestStep.to_dict()`` only preserves ``action/target/value/timeout``.
            API-specific keys such as ``expected_status``, ``extract``, ``headers``,
            and ``body`` are lost.  For full fidelity, prefer passing dict-based
            specs via ``execute()`` or ``_run_test_from_dict()``.
        """
        step_dicts = [
            s.to_dict() if isinstance(s, TestStep) else s for s in spec.steps
        ]
        assertion_dicts = [
            a.to_dict() if isinstance(a, TestAssertion) else a for a in spec.assertions
        ]
        return await self._run_steps(
            test_id=spec.id,
            test_name=spec.name,
            steps=step_dicts,
            assertions=assertion_dicts,
            base_url=base_url,
        )

    async def _run_test_from_dict(self, data: dict, *, base_url: str = "") -> TestResult:
        """Run a test from a raw dict, preserving all step metadata."""
        import uuid

        return await self._run_steps(
            test_id=data.get("id", str(uuid.uuid4())),
            test_name=data.get("name", ""),
            steps=data.get("steps", []),
            assertions=data.get("assertions", []),
            base_url=base_url,
        )

    async def _run_steps(
        self,
        *,
        test_id: str,
        test_name: str,
        steps: list[dict],
        assertions: list[dict],
        base_url: str,
    ) -> TestResult:
        """Core test runner operating on raw dicts."""
        self.logger.info("Running API test", test_id=test_id, test_name=test_name)

        start = time.monotonic()
        steps_passed = 0
        steps_failed = 0
        error_message: str | None = None
        request_results: list[_RequestResult] = []

        async with httpx.AsyncClient(timeout=self._timeout) as client:
            try:
                for step_dict in steps:
                    req_result = await self._execute_request(client, step_dict, base_url)
                    request_results.append(req_result)

                    if not req_result.success:
                        steps_failed += 1
                        error_message = req_result.error
                        break

                    steps_passed += 1

                    # Variable extraction from step metadata
                    extractions: dict[str, str] = step_dict.get("extract", {})
                    for var_name, json_path in extractions.items():
                        self._variables[var_name] = self._extract_value(
                            req_result.body, json_path
                        )

                # Check assertions
                for assertion_dict in assertions:
                    if not self._check_assertion(assertion_dict, request_results):
                        steps_failed += 1
                        error_message = f"Assertion failed: {assertion_dict}"
                        break

            except Exception as exc:
                error_message = str(exc)
                self.logger.error("API test error", error=str(exc))

        duration = time.monotonic() - start
        status = TestStatus.PASSED if error_message is None else TestStatus.FAILED

        self.logger.info(
            "API test complete",
            test_id=test_id,
            status=str(status),
            steps_passed=steps_passed,
        )

        return TestResult(
            test_id=test_id,
            status=status,
            duration_seconds=round(duration, 3),
            error_message=error_message,
            steps_passed=steps_passed,
            steps_failed=steps_failed,
        )

    # ------------------------------------------------------------------
    # Variable helpers
    # ------------------------------------------------------------------

    def set_auth_token(self, token: str) -> None:
        """Set the Bearer token added to every request."""
        self._auth_token = token

    def set_variable(self, name: str, value: Any) -> None:
        """Set a variable for ``{{name}}`` substitution."""
        self._variables[name] = value

    def clear_variables(self) -> None:
        """Clear all extracted/set variables."""
        self._variables.clear()

    # ------------------------------------------------------------------
    # Internal: request execution
    # ------------------------------------------------------------------

    async def _execute_request(
        self,
        client: httpx.AsyncClient,
        step: dict,
        base_url: str,
    ) -> _RequestResult:
        """Execute a single HTTP request described by *step*."""
        action = step.get("action", "get").upper()
        if action == "REQUEST":
            action = step.get("method", "GET").upper()

        target = step.get("target", "/")
        url = target if target.startswith("http") else f"{base_url.rstrip('/')}{target}"
        url = self._substitute_variables(url)

        # Headers
        headers: dict[str, str] = dict(step.get("headers", {}))
        if self._auth_token and "Authorization" not in headers:
            headers["Authorization"] = f"Bearer {self._auth_token}"

        # Body
        body = step.get("value") or step.get("body")
        if isinstance(body, str):
            body = self._substitute_variables(body)
            try:
                body = json.loads(body)
            except json.JSONDecodeError:
                pass

        expected_status = step.get("expected_status", 200)
        start = time.monotonic()

        try:
            response = await self._send(client, action, url, headers, body)
            elapsed_ms = int((time.monotonic() - start) * 1000)

            try:
                response_body = response.json()
            except Exception:
                response_body = response.text

            if isinstance(expected_status, list):
                success = response.status_code in expected_status
            else:
                success = response.status_code == expected_status

            return _RequestResult(
                method=action,
                url=url,
                status_code=response.status_code,
                response_time_ms=elapsed_ms,
                headers=dict(response.headers),
                body=response_body,
                success=success,
                error=(
                    None
                    if success
                    else f"Expected status {expected_status}, got {response.status_code}"
                ),
            )

        except Exception as exc:
            elapsed_ms = int((time.monotonic() - start) * 1000)
            return _RequestResult(
                method=action,
                url=url,
                status_code=0,
                response_time_ms=elapsed_ms,
                headers={},
                body=None,
                success=False,
                error=str(exc),
            )

    @staticmethod
    async def _send(
        client: httpx.AsyncClient,
        method: str,
        url: str,
        headers: dict[str, str],
        body: Any,
    ) -> httpx.Response:
        """Dispatch the actual HTTP call."""
        if method == "GET":
            return await client.get(url, headers=headers)
        if method == "POST":
            return await client.post(url, headers=headers, json=body)
        if method == "PUT":
            return await client.put(url, headers=headers, json=body)
        if method == "DELETE":
            return await client.delete(url, headers=headers)
        if method == "PATCH":
            return await client.patch(url, headers=headers, json=body)
        raise ValueError(f"Unsupported HTTP method: {method}")

    # ------------------------------------------------------------------
    # Internal: variable substitution & extraction
    # ------------------------------------------------------------------

    def _substitute_variables(self, text: str) -> str:
        """Replace ``{{var}}`` and ``${var}`` placeholders in *text*."""
        for name, value in self._variables.items():
            text = text.replace(f"{{{{{name}}}}}", str(value))
            text = text.replace(f"${{{name}}}", str(value))
        return text

    @staticmethod
    def _extract_value(data: Any, json_path: str) -> Any:
        """Extract a value using a simple JSONPath (e.g. ``$.user.id``)."""
        parts = json_path.replace("$.", "").split(".")
        current = data
        for part in parts:
            if isinstance(current, dict):
                current = current.get(part)
            elif isinstance(current, list) and part.isdigit():
                current = current[int(part)]
            else:
                return None
        return current

    # ------------------------------------------------------------------
    # Internal: assertion checking
    # ------------------------------------------------------------------

    def _check_assertion(
        self, assertion: dict, requests: list[_RequestResult]
    ) -> bool:
        """Evaluate a single assertion against collected request results."""
        atype = assertion.get("type", "").lower()
        expected = assertion.get("expected")

        if atype == "status_code":
            if requests:
                return requests[-1].status_code == int(expected)

        elif atype == "response_contains":
            if requests:
                body = requests[-1].body
                if isinstance(body, dict):
                    return expected in json.dumps(body)
                return expected in str(body)

        elif atype == "response_time_under":
            if requests:
                return requests[-1].response_time_ms < int(expected)

        elif atype == "header_exists":
            target = assertion.get("target")
            if requests and target:
                return target.lower() in {k.lower() for k in requests[-1].headers}

        self.logger.warning("Unknown assertion type", assertion_type=atype)
        return False


# ---------------------------------------------------------------------------
# Internal data class (module-private)
# ---------------------------------------------------------------------------


class _RequestResult:
    """Lightweight container for a single HTTP request outcome."""

    __slots__ = (
        "method",
        "url",
        "status_code",
        "response_time_ms",
        "headers",
        "body",
        "success",
        "error",
    )

    def __init__(
        self,
        *,
        method: str,
        url: str,
        status_code: int,
        response_time_ms: int,
        headers: dict,
        body: Any,
        success: bool,
        error: str | None = None,
    ):
        self.method = method
        self.url = url
        self.status_code = status_code
        self.response_time_ms = response_time_ms
        self.headers = headers
        self.body = body
        self.success = success
        self.error = error
