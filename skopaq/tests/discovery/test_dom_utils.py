"""Tests for DOM hashing and distillation."""
import pytest
from src.discovery.dom_utils import compute_dom_hash, distill_dom


class TestComputeDomHash:
    def test_strips_dynamic_content(self):
        html1 = '<div class="main"><span id="time">12:00</span><a href="/about">About</a></div>'
        html2 = '<div class="main"><span id="time">13:00</span><a href="/about">About</a></div>'
        assert compute_dom_hash(html1) == compute_dom_hash(html2)

    def test_different_structure_different_hash(self):
        html1 = '<div><a href="/about">About</a></div>'
        html2 = '<div><a href="/about">About</a><a href="/contact">Contact</a></div>'
        assert compute_dom_hash(html1) != compute_dom_hash(html2)

    def test_empty_html(self):
        assert compute_dom_hash("") == compute_dom_hash("")

    def test_strips_session_ids(self):
        html1 = '<input name="csrf" value="abc123"><form action="/submit">Go</form>'
        html2 = '<input name="csrf" value="xyz789"><form action="/submit">Go</form>'
        assert compute_dom_hash(html1) == compute_dom_hash(html2)


class TestDistillDom:
    def test_extracts_interactive_elements(self):
        html = """
        <html><body>
            <nav><a href="/home">Home</a><a href="/about">About</a></nav>
            <main>
                <h1>Welcome</h1>
                <form action="/login">
                    <input type="email" placeholder="Email" id="email">
                    <input type="password" placeholder="Password" id="pass">
                    <button type="submit">Log In</button>
                </form>
            </main>
        </body></html>
        """
        result = distill_dom(html)
        assert "links" in result
        assert "forms" in result
        assert "buttons" in result
        assert "inputs" in result
        assert len(result["links"]) >= 2
        assert len(result["inputs"]) >= 2

    def test_empty_html(self):
        result = distill_dom("")
        assert result["links"] == []
        assert result["forms"] == []
