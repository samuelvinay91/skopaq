"""Tests for the export engine — multi-language test code generation."""

import pytest

from src.export import ExportConfig, ExportEngine, ExportResult, SupportedFramework, SupportedLanguage
from src.export.models import FRAMEWORK_SUPPORT


# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------

LOGIN_SPEC = {
    "id": "test-login-001",
    "name": "Login Flow",
    "description": "Verify user can log in with valid credentials",
    "steps": [
        {"action": "goto", "target": "/login", "description": "Navigate to login page"},
        {"action": "fill", "target": "#email", "value": "user@example.com", "description": "Enter email"},
        {"action": "fill", "target": "#password", "value": "s3cret", "description": "Enter password"},
        {"action": "click", "target": "button[type=submit]", "description": "Click submit"},
    ],
    "assertions": [
        {"type": "url_contains", "expected": "/dashboard"},
        {"type": "element_visible", "target": ".welcome-banner"},
        {"type": "text_contains", "target": ".welcome-banner", "expected": "Welcome"},
    ],
}

SEARCH_SPEC = {
    "id": "test-search-002",
    "name": "Product Search",
    "description": "Search for a product and verify results",
    "steps": [
        {"action": "goto", "target": "/products"},
        {"action": "fill", "target": "#search-input", "value": "laptop"},
        {"action": "press_key", "target": "#search-input", "value": "Enter"},
        {"action": "wait", "target": ".results-list", "timeout": 5000},
    ],
    "assertions": [
        {"type": "element_visible", "target": ".results-list"},
        {"type": "text_contains", "target": ".results-count", "expected": "results"},
    ],
}

CHECKOUT_SPEC = {
    "id": "test-checkout-003",
    "name": "Checkout Flow",
    "description": "Complete a checkout process",
    "steps": [
        {"action": "goto", "target": "/cart"},
        {"action": "click", "target": "#checkout-btn"},
        {"action": "fill", "target": "#card-number", "value": "4111111111111111"},
        {"action": "click", "target": "#pay-btn"},
    ],
    "assertions": [
        {"type": "url_contains", "expected": "/confirmation"},
        {"type": "text_contains", "target": ".order-status", "expected": "confirmed"},
    ],
}


@pytest.fixture
def engine():
    return ExportEngine()


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------


class TestExportPlaywrightPython:
    """Export a login test spec and verify it produces valid Python/Playwright code."""

    def test_export_playwright_python(self, engine: ExportEngine):
        config = ExportConfig(language="python", framework="playwright")
        result = engine.export(LOGIN_SPEC, config)

        assert result.success is True
        assert result.error is None
        assert result.language == SupportedLanguage.PYTHON
        assert result.framework == SupportedFramework.PLAYWRIGHT_PYTHON
        assert result.file_extension == ".py"

        code = result.code

        # Playwright + async markers
        assert "playwright" in code.lower()
        assert "async" in code

        # Steps appear in generated code
        assert "page.goto" in code
        assert "page.fill" in code
        assert "page.click" in code

        # Metadata populated
        assert result.metadata["test_name"] == "Login Flow"
        assert result.metadata["steps_count"] == 4
        assert result.metadata["assertions_count"] == 3


class TestExportTypeScriptPlaywright:
    """Verify TypeScript export produces .ts extension and TS syntax."""

    def test_export_typescript_playwright(self, engine: ExportEngine):
        config = ExportConfig(language="typescript", framework="playwright-ts")
        result = engine.export(LOGIN_SPEC, config)

        assert result.success is True
        assert result.file_extension == ".ts"
        assert result.language == SupportedLanguage.TYPESCRIPT

        code = result.code
        assert "import" in code
        assert "@playwright/test" in code
        assert "await" in code
        assert "page.goto" in code


class TestExportJavaSelenium:
    """Verify Java Selenium output."""

    def test_export_java_selenium(self, engine: ExportEngine):
        config = ExportConfig(language="java", framework="selenium-java")
        result = engine.export(LOGIN_SPEC, config)

        assert result.success is True
        assert result.file_extension == ".java"
        assert result.language == SupportedLanguage.JAVA

        code = result.code
        assert "import org.openqa.selenium" in code
        assert "WebDriver" in code
        assert "public class" in code
        assert "driver.get" in code


class TestExportBatch:
    """Export multiple specs in a single call and verify all succeed."""

    def test_export_batch(self, engine: ExportEngine):
        specs = [LOGIN_SPEC, SEARCH_SPEC, CHECKOUT_SPEC]
        config = ExportConfig(language="python", framework="playwright")

        results = engine.export_batch(specs, config)

        assert len(results) == 3
        for r in results:
            assert r.success is True
            assert r.code  # non-empty
            assert r.language == SupportedLanguage.PYTHON


class TestSupportedCombinations:
    """Verify at least 6 languages are supported."""

    def test_supported_combinations(self, engine: ExportEngine):
        combos = engine.get_supported_combinations()

        # At least 6 languages
        assert len(combos) >= 6

        expected_languages = {"python", "typescript", "java", "csharp", "ruby", "go"}
        assert expected_languages.issubset(set(combos.keys()))

        # Each language has at least one framework
        for lang, frameworks in combos.items():
            assert len(frameworks) >= 1, f"{lang} should have at least one framework"

    def test_framework_support_map(self):
        """FRAMEWORK_SUPPORT maps all SupportedLanguage members."""
        for lang in SupportedLanguage:
            assert lang in FRAMEWORK_SUPPORT, f"{lang.value} missing from FRAMEWORK_SUPPORT"


class TestExportWithAssertions:
    """Verify that assertions appear in generated code."""

    def test_export_with_assertions(self, engine: ExportEngine):
        config = ExportConfig(language="python", framework="playwright")
        result = engine.export(LOGIN_SPEC, config)

        assert result.success is True
        code = result.code

        # Assertion markers
        assert "Assertions" in code

        # Specific assertion types present
        assert "to_be_visible" in code or "expect" in code
        assert "dashboard" in code  # from url_contains assertion
        assert "Welcome" in code  # from text_contains assertion

    def test_assertions_in_typescript(self, engine: ExportEngine):
        config = ExportConfig(language="typescript", framework="playwright-ts")
        result = engine.export(LOGIN_SPEC, config)

        code = result.code
        assert "toBeVisible" in code or "expect" in code
        assert "dashboard" in code

    def test_assertions_in_java(self, engine: ExportEngine):
        config = ExportConfig(language="java", framework="selenium-java")
        result = engine.export(LOGIN_SPEC, config)

        code = result.code
        assert "assert" in code.lower() or "Assert" in code
        assert "dashboard" in code


class TestInvalidFramework:
    """Verify graceful error handling for invalid framework."""

    def test_invalid_framework_string(self, engine: ExportEngine):
        """Passing an unknown framework string raises ValueError during config creation."""
        with pytest.raises(ValueError):
            ExportConfig(language="python", framework="nonexistent-framework")

    def test_mismatched_language_framework(self, engine: ExportEngine):
        """Using a framework not valid for the chosen language returns an error result."""
        config = ExportConfig.__new__(ExportConfig)
        config.language = SupportedLanguage.PYTHON
        config.framework = SupportedFramework.ROD  # Go framework, not Python
        config.include_comments = True
        config.include_assertions = True
        config.base_url_variable = "base_url"
        config.test_class_name = None
        config.async_style = True
        config.page_object_pattern = False
        config.data_driven = False
        config.custom_imports = []
        config.custom_fixtures = {}

        result = engine.export(LOGIN_SPEC, config)

        assert result.success is False
        assert result.error is not None
        assert "not supported" in result.error.lower() or "rod" in result.error.lower()

    def test_no_template_for_framework(self, engine: ExportEngine):
        """Frameworks with no registered template return an error result."""
        # Puppeteer is a valid SupportedFramework but has no template in TEMPLATE_REGISTRY
        config = ExportConfig(language="typescript", framework="puppeteer")
        result = engine.export(LOGIN_SPEC, config)

        assert result.success is False
        assert result.error is not None


class TestExportEdgeCases:
    """Additional coverage for edge cases."""

    def test_default_config(self, engine: ExportEngine):
        """Export with default config (Python Playwright)."""
        result = engine.export(LOGIN_SPEC)
        assert result.success is True
        assert result.language == SupportedLanguage.PYTHON

    def test_empty_steps(self, engine: ExportEngine):
        """Export a spec with no steps should still succeed."""
        spec = {"id": "empty-001", "name": "Empty Test", "steps": [], "assertions": []}
        result = engine.export(spec)
        assert result.success is True
        assert result.code  # still has boilerplate

    def test_csharp_selenium(self, engine: ExportEngine):
        """Verify C# Selenium output."""
        config = ExportConfig(language="csharp", framework="selenium-csharp")
        result = engine.export(LOGIN_SPEC, config)

        assert result.success is True
        assert result.file_extension == ".cs"
        assert "using NUnit.Framework;" in result.code
        assert "IWebDriver" in result.code

    def test_ruby_capybara(self, engine: ExportEngine):
        """Verify Ruby Capybara output."""
        config = ExportConfig(language="ruby", framework="capybara")
        result = engine.export(LOGIN_SPEC, config)

        assert result.success is True
        assert result.file_extension == ".rb"
        assert "capybara" in result.code.lower()
        assert "visit" in result.code

    def test_go_rod(self, engine: ExportEngine):
        """Verify Go Rod output."""
        config = ExportConfig(language="go", framework="rod")
        result = engine.export(LOGIN_SPEC, config)

        assert result.success is True
        assert result.file_extension == ".go"
        assert "go-rod/rod" in result.code
        assert "func Test" in result.code

    def test_dependencies_populated(self, engine: ExportEngine):
        """Dependencies list is populated for the chosen framework."""
        config = ExportConfig(language="python", framework="playwright")
        result = engine.export(LOGIN_SPEC, config)

        assert result.success is True
        assert "playwright" in result.dependencies

    def test_preview(self, engine: ExportEngine):
        """preview() returns truncated code."""
        preview = engine.preview(LOGIN_SPEC, max_lines=5)
        lines = preview.strip().split("\n")
        # Should be truncated (original code is more than 5 lines)
        assert len(lines) <= 7  # 5 lines + potential "... (N more lines)" line

    def test_to_dict(self, engine: ExportEngine):
        """ExportResult.to_dict() serializes correctly."""
        result = engine.export(LOGIN_SPEC)
        d = result.to_dict()
        assert d["success"] is True
        assert d["language"] == "python"
        assert d["framework"] == "playwright"
        assert isinstance(d["code"], str)
        assert isinstance(d["imports"], list)
