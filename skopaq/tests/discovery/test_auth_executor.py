"""Tests for AuthExecutor."""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from src.discovery.auth_executor import AuthExecutor


class TestAuthExecutor:
    def test_create_with_credentials(self):
        ae = AuthExecutor(username="user@test.com", password="secret")
        assert ae.username == "user@test.com"
        assert ae.authenticated is False

    def test_create_from_env(self):
        with patch.dict("os.environ", {"SKOPAQ_USER": "env@test.com", "SKOPAQ_PASS": "envpass"}):
            ae = AuthExecutor.from_env()
            assert ae.username == "env@test.com"

    def test_create_from_env_missing(self):
        with patch.dict("os.environ", {}, clear=True):
            ae = AuthExecutor.from_env()
            assert ae.username is None

    def test_has_credentials(self):
        ae = AuthExecutor(username="user", password="pass")
        assert ae.has_credentials is True
        ae2 = AuthExecutor()
        assert ae2.has_credentials is False

    @pytest.mark.asyncio
    async def test_detect_login_form(self):
        ae = AuthExecutor(username="user", password="pass")
        page = AsyncMock()
        page.query_selector = AsyncMock(return_value=MagicMock())
        result = await ae.detect_login_form(page)
        assert result is True

    @pytest.mark.asyncio
    async def test_detect_no_login_form(self):
        ae = AuthExecutor(username="user", password="pass")
        page = AsyncMock()
        page.query_selector = AsyncMock(return_value=None)
        result = await ae.detect_login_form(page)
        assert result is False
