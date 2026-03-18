"""HTML formatter — self-contained HTML report with embedded CSS and screenshots."""
from __future__ import annotations

import html

from src.reports.models import PipelineReport, TestResultDetail


def format_html(report: PipelineReport) -> str:
    """Render a PipelineReport as a self-contained HTML page."""
    s = report.summary

    verdict_class = {"passed": "pass", "failed": "fail", "partial": "warn"}.get(s.verdict, "")
    verdict_icon = {"passed": "&#x2705;", "failed": "&#x274C;", "partial": "&#x26A0;"}.get(s.verdict, "")

    test_rows = "\n".join(_test_row(r, i) for i, r in enumerate(report.test_results))
    test_scenario_blocks = "\n".join(
        _test_scenario_block(r, i) for i, r in enumerate(report.test_results)
    )
    healing_rows = "\n".join(_healing_row(h) for h in report.healing)
    trace_rows = "\n".join(_trace_row(a) for a in report.agent_trace)

    # Failed test details with screenshots
    failed_details = "\n".join(
        _failed_detail(r) for r in report.test_results if r.status == "failed"
    )

    # App map section
    app_map_section = _app_map_section(report)

    # AI usage summary
    ai_summary = _ai_usage_summary(report)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Skopaq Report — {html.escape(s.app_url)}</title>
<style>
:root {{ --pass: #22c55e; --fail: #ef4444; --warn: #f59e0b; --bg: #0f172a; --card: #1e293b; --text: #e2e8f0; --dim: #94a3b8; --border: #334155; --accent: #6366f1; }}
* {{ margin: 0; padding: 0; box-sizing: border-box; }}
body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: var(--bg); color: var(--text); padding: 2rem; max-width: 1100px; margin: 0 auto; }}
h1 {{ font-size: 1.5rem; margin-bottom: 1.5rem; }}
h2 {{ font-size: 1.15rem; margin: 2rem 0 0.75rem; color: var(--dim); text-transform: uppercase; letter-spacing: 0.05em; font-weight: 600; }}
.card {{ background: var(--card); border-radius: 8px; padding: 1.25rem; margin-bottom: 1rem; border: 1px solid var(--border); }}
.verdict {{ display: inline-block; padding: 0.25rem 0.75rem; border-radius: 4px; font-weight: 700; font-size: 0.875rem; }}
.verdict.pass {{ background: rgba(34,197,94,0.15); color: var(--pass); }}
.verdict.fail {{ background: rgba(239,68,68,0.15); color: var(--fail); }}
.verdict.warn {{ background: rgba(245,158,11,0.15); color: var(--warn); }}
.stats {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(120px, 1fr)); gap: 0.75rem; margin: 1rem 0; }}
.stat {{ text-align: center; }}
.stat .num {{ font-size: 1.75rem; font-weight: 700; }}
.stat .num.green {{ color: var(--pass); }}
.stat .num.red {{ color: var(--fail); }}
.stat .num.yellow {{ color: var(--warn); }}
.stat .label {{ font-size: 0.75rem; color: var(--dim); text-transform: uppercase; }}
table {{ width: 100%; border-collapse: collapse; font-size: 0.875rem; }}
th {{ text-align: left; padding: 0.5rem; color: var(--dim); border-bottom: 1px solid var(--border); font-weight: 600; }}
td {{ padding: 0.5rem; border-bottom: 1px solid var(--border); }}
tr:hover {{ background: rgba(255,255,255,0.02); }}
.status-pass, .status-passed {{ color: var(--pass); }}
.status-fail, .status-failed {{ color: var(--fail); }}
.status-healed {{ color: var(--warn); }}
.error-msg {{ font-family: monospace; font-size: 0.8rem; color: var(--fail); background: rgba(239,68,68,0.1); padding: 0.5rem; border-radius: 4px; margin-top: 0.5rem; word-break: break-all; }}
.screenshot {{ max-width: 100%; border-radius: 4px; margin-top: 0.5rem; border: 1px solid var(--border); }}
.footer {{ margin-top: 3rem; text-align: center; color: var(--dim); font-size: 0.75rem; }}
/* Test scenario expand/collapse */
.scenario-toggle {{ cursor: pointer; user-select: none; }}
.scenario-toggle:hover {{ background: rgba(255,255,255,0.04); }}
.scenario-toggle td:first-child::before {{ content: "\\25B6"; margin-right: 0.5rem; font-size: 0.7rem; color: var(--dim); transition: transform 0.2s; display: inline-block; }}
.scenario-toggle.open td:first-child::before {{ transform: rotate(90deg); }}
.scenario-block {{ display: none; }}
.scenario-block.open {{ display: table-row; }}
.scenario-content {{ padding: 0.75rem 1rem; }}
.step-list {{ list-style: none; padding: 0; margin: 0.5rem 0; }}
.step-list li {{ padding: 0.3rem 0; font-size: 0.82rem; font-family: monospace; color: var(--text); border-left: 2px solid var(--border); padding-left: 0.75rem; margin-bottom: 0.25rem; }}
.step-action {{ color: var(--accent); font-weight: 600; }}
.step-target {{ color: var(--dim); }}
.step-value {{ color: var(--warn); }}
.assertion-list {{ list-style: none; padding: 0; margin: 0.5rem 0; }}
.assertion-list li {{ padding: 0.3rem 0; font-size: 0.82rem; font-family: monospace; border-left: 2px solid var(--pass); padding-left: 0.75rem; margin-bottom: 0.25rem; }}
.section-label {{ font-size: 0.7rem; text-transform: uppercase; color: var(--dim); margin-top: 0.5rem; letter-spacing: 0.05em; }}
.tags {{ margin-top: 0.4rem; }}
.tag {{ display: inline-block; font-size: 0.7rem; padding: 0.1rem 0.4rem; border-radius: 3px; background: rgba(99,102,241,0.15); color: var(--accent); margin-right: 0.3rem; }}
/* AI metrics */
.ai-summary {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 0.75rem; margin: 0.75rem 0; }}
.ai-metric {{ background: rgba(99,102,241,0.08); border-radius: 6px; padding: 0.75rem; border: 1px solid rgba(99,102,241,0.2); }}
.ai-metric .metric-label {{ font-size: 0.7rem; text-transform: uppercase; color: var(--dim); margin-bottom: 0.25rem; }}
.ai-metric .metric-value {{ font-size: 1.1rem; font-weight: 600; }}
.model-badge {{ display: inline-block; font-size: 0.7rem; padding: 0.1rem 0.4rem; border-radius: 3px; background: rgba(99,102,241,0.15); color: var(--accent); font-family: monospace; }}
</style>
</head>
<body>

<h1>{verdict_icon} Skopaq Test Report</h1>

<div class="card">
  <div><span class="verdict {verdict_class}">{html.escape(str(s.verdict).upper())}</span></div>
  <div style="margin-top:0.5rem;color:var(--dim);font-size:0.875rem;">
    {html.escape(s.app_url)} &middot; Run <code>{html.escape(s.run_id[:8])}</code>
  </div>
  <div class="stats">
    <div class="stat"><div class="num">{s.total_tests}</div><div class="label">Total</div></div>
    <div class="stat"><div class="num green">{s.passed}</div><div class="label">Passed</div></div>
    <div class="stat"><div class="num red">{s.failed}</div><div class="label">Failed</div></div>
    <div class="stat"><div class="num yellow">{s.healed}</div><div class="label">Healed</div></div>
    <div class="stat"><div class="num">{s.pass_rate:.0f}%</div><div class="label">Pass Rate</div></div>
    <div class="stat"><div class="num">${s.total_cost_usd:.4f}</div><div class="label">Cost</div></div>
  </div>
</div>

{"" if not report.test_results else f'''
<h2>Test Results &amp; Scenarios</h2>
<div class="card">
<table>
<tr><th style="width:40%">Test</th><th>Status</th><th>Duration</th><th>Steps</th><th>Assertions</th></tr>
{test_rows}
{test_scenario_blocks}
</table>
</div>
'''}

{app_map_section}

{"" if not failed_details else f'''
<h2>Failed Tests — Details</h2>
{failed_details}
'''}

{"" if not report.healing else f'''
<h2>Self-Healing</h2>
<div class="card">
<table>
<tr><th>Test</th><th>Fix Applied</th><th>Result</th></tr>
{healing_rows}
</table>
</div>
'''}

{"" if not report.agent_trace else f'''
<h2>Agent Processing Trace</h2>
{ai_summary}
<div class="card">
<table>
<tr><th>Agent</th><th>Phase</th><th>Model</th><th>Tokens (in/out)</th><th>Cost</th><th>Duration</th><th>Detail</th></tr>
{trace_rows}
</table>
</div>
'''}

<div class="footer">Generated by Skopaq at {html.escape(report.generated_at)}</div>

<script>
document.querySelectorAll('.scenario-toggle').forEach(function(row) {{
  row.addEventListener('click', function() {{
    var idx = this.dataset.idx;
    var block = document.getElementById('scenario-' + idx);
    if (block) {{
      this.classList.toggle('open');
      block.classList.toggle('open');
    }}
  }});
}});
</script>
</body>
</html>"""


def _test_row(r: TestResultDetail, idx: int) -> str:
    name = html.escape(r.test_name or r.test_id[:12])
    if r.status == "passed":
        status_class = "status-passed"
    elif r.status == "failed":
        status_class = "status-failed"
    elif r.status == "healed":
        status_class = "status-healed"
    else:
        status_class = ""
    total_steps = r.steps_passed + r.steps_failed
    steps = f"{r.steps_passed}/{total_steps}" if total_steps else f"{len(r.steps)}"
    has_scenario = bool(r.steps or r.assertions)
    toggle_class = "scenario-toggle" if has_scenario else ""
    data_attr = f'data-idx="{idx}"' if has_scenario else ""
    assertion_count = str(len(r.assertions)) if r.assertions else "—"
    return (
        f'<tr class="{toggle_class}" {data_attr}><td>{name}</td>'
        f"<td class='{status_class}'>{html.escape(r.status)}</td>"
        f"<td>{r.duration_seconds:.2f}s</td>"
        f"<td>{steps}</td>"
        f"<td>{assertion_count}</td></tr>"
    )


def _test_scenario_block(r: TestResultDetail, idx: int) -> str:
    if not r.steps and not r.assertions:
        return ""

    parts: list[str] = []

    # Description
    if r.description:
        parts.append(f'<div style="margin-bottom:0.5rem;color:var(--dim);font-size:0.82rem;">{html.escape(r.description)}</div>')

    # Steps
    if r.steps:
        parts.append('<div class="section-label">Steps</div>')
        parts.append('<ul class="step-list">')
        for st in r.steps:
            value_part = f' <span class="step-value">"{html.escape(st.value)}"</span>' if st.value else ""
            parts.append(
                f'<li><span class="step-action">{html.escape(st.action)}</span> '
                f'<span class="step-target">{html.escape(st.target)}</span>'
                f'{value_part}</li>'
            )
        parts.append("</ul>")

    # Assertions
    if r.assertions:
        parts.append('<div class="section-label">Assertions</div>')
        parts.append('<ul class="assertion-list">')
        for a in r.assertions:
            target = f" → {html.escape(a.target)}" if a.target else ""
            expected = f' = "{html.escape(a.expected)}"' if a.expected else ""
            parts.append(f"<li>{html.escape(a.type)}{target}{expected}</li>")
        parts.append("</ul>")

    # Tags
    if r.tags:
        parts.append('<div class="tags">')
        for tag in r.tags:
            parts.append(f'<span class="tag">{html.escape(tag)}</span>')
        parts.append("</div>")

    content = "\n".join(parts)
    return (
        f'<tr class="scenario-block" id="scenario-{idx}">'
        f'<td colspan="5"><div class="scenario-content">{content}</div></td></tr>'
    )


def _failed_detail(r: TestResultDetail) -> str:
    name = html.escape(r.test_name or r.test_id[:12])
    error = html.escape(r.error_message or "No error message")
    screenshot_html = ""
    if r.screenshot_b64:
        screenshot_html = (
            f'<img class="screenshot" src="data:image/png;base64,{r.screenshot_b64}" '
            f'alt="Screenshot for {name}">'
        )
    return f"""<div class="card">
<strong>{name}</strong> <code style="color:var(--dim)">{html.escape(r.test_id[:8])}</code>
<div class="error-msg">{error}</div>
{screenshot_html}
</div>"""


def _healing_row(h) -> str:
    name = html.escape(h.test_name or h.test_id[:12])
    fix = html.escape(h.fix_applied or "—")
    result = '<span class="status-pass">Success</span>' if h.success else '<span class="status-fail">Failed</span>'
    return f"<tr><td>{name}</td><td>{fix}</td><td>{result}</td></tr>"


def _trace_row(a) -> str:
    name = html.escape(a.agent_name)
    phase = html.escape(a.phase)
    status_class = {"completed": "status-pass", "failed": "status-fail"}.get(a.status, "")
    model = f'<span class="model-badge">{html.escape(a.model)}</span>' if a.model else "—"
    tokens = f"{a.input_tokens:,} / {a.output_tokens:,}" if (a.input_tokens or a.output_tokens) else "—"
    detail = html.escape(a.detail)[:80] if a.detail else ""
    return (
        f"<tr><td>{name}</td><td>{phase}</td>"
        f"<td>{model}</td>"
        f"<td>{tokens}</td>"
        f"<td class='{status_class}'>${a.cost_usd:.4f}</td>"
        f"<td>{a.duration_seconds:.1f}s</td>"
        f"<td style='font-size:0.8rem;color:var(--dim)'>{detail}</td></tr>"
    )


def _app_map_section(report: PipelineReport) -> str:
    """Render the App Map section from exploration_graph data."""
    graph = report.exploration_graph
    if not graph:
        return ""

    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])

    if not nodes:
        return ""

    # Node table rows
    node_rows: list[str] = []
    for n in nodes:
        title = html.escape(n.get("title", ""))
        url = html.escape(n.get("url", ""))
        status = n.get("status", "unknown")
        coverage = n.get("exploration_coverage", 0.0)
        page_type = html.escape(n.get("page_type", ""))
        depth = n.get("depth", 0)

        status_class = "status-pass" if status == "explored" else "status-healed" if status == "discovered" else ""
        coverage_pct = f"{coverage * 100:.0f}%"

        node_rows.append(
            f"<tr>"
            f"<td>{title}</td>"
            f"<td style='font-size:0.8rem;color:var(--dim)'>{url}</td>"
            f"<td class='{status_class}'>{html.escape(status)}</td>"
            f"<td>{coverage_pct}</td>"
            f"<td>{page_type}</td>"
            f"<td>{depth}</td>"
            f"</tr>"
        )

    # Edge table rows
    edge_rows: list[str] = []
    node_title_map = {n.get("id", ""): n.get("title", n.get("id", "")) for n in nodes}
    for e in edges:
        src = html.escape(node_title_map.get(e.get("source_node_id", ""), "?"))
        tgt = html.escape(node_title_map.get(e.get("target_node_id", ""), "?"))
        action = e.get("action", {})
        label = html.escape(action.get("element_label", "") or action.get("type", ""))
        action_type = html.escape(action.get("type", ""))
        reliability = e.get("reliability_score", 0.0)
        exec_count = e.get("execution_count", 0)

        edge_rows.append(
            f"<tr>"
            f"<td>{src} &rarr; {tgt}</td>"
            f"<td>{label}</td>"
            f"<td>{action_type}</td>"
            f"<td>{reliability:.1f}</td>"
            f"<td>{exec_count}</td>"
            f"</tr>"
        )

    nodes_table = "\n".join(node_rows)
    edges_table = "\n".join(edge_rows)

    edges_section = ""
    if edge_rows:
        edges_section = f"""
<div style="margin-top:1rem;">
<strong style="color:var(--dim);font-size:0.8rem;text-transform:uppercase;">Transitions</strong>
<table>
<tr><th>Transition</th><th>Label</th><th>Action</th><th>Reliability</th><th>Executions</th></tr>
{edges_table}
</table>
</div>"""

    return f"""
<h2>App Map</h2>
<div class="card">
<strong style="color:var(--dim);font-size:0.8rem;text-transform:uppercase;">Pages ({len(nodes)})</strong>
<table>
<tr><th>Title</th><th>URL</th><th>Status</th><th>Coverage</th><th>Type</th><th>Depth</th></tr>
{nodes_table}
</table>
{edges_section}
</div>
"""


def _ai_usage_summary(report: PipelineReport) -> str:
    """Render an AI usage summary card above the agent trace table."""
    if not report.agent_trace:
        return ""
    total_input = sum(a.input_tokens for a in report.agent_trace)
    total_output = sum(a.output_tokens for a in report.agent_trace)
    total_cost = report.cost.total_usd
    models_used = sorted({a.model for a in report.agent_trace if a.model})

    model_badges = " ".join(
        f'<span class="model-badge">{html.escape(m)}</span>' for m in models_used
    ) or "—"

    return f"""<div class="card">
<div class="ai-summary">
  <div class="ai-metric">
    <div class="metric-label">Total Input Tokens</div>
    <div class="metric-value">{total_input:,}</div>
  </div>
  <div class="ai-metric">
    <div class="metric-label">Total Output Tokens</div>
    <div class="metric-value">{total_output:,}</div>
  </div>
  <div class="ai-metric">
    <div class="metric-label">Total AI Cost</div>
    <div class="metric-value">${total_cost:.4f}</div>
  </div>
  <div class="ai-metric">
    <div class="metric-label">Models Used</div>
    <div class="metric-value">{model_badges}</div>
  </div>
</div>
</div>"""
