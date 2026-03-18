"""Markdown formatter — render PipelineReport as Markdown."""
from __future__ import annotations

from src.reports.models import PipelineReport


def format_markdown(report: PipelineReport) -> str:
    """Render a PipelineReport as a Markdown document."""
    lines: list[str] = []
    s = report.summary

    # Title
    icon = {"passed": "✅", "failed": "❌", "partial": "⚠️"}.get(s.verdict, "")
    lines.append(f"# {icon} Skopaq Test Report — {s.verdict.upper()}")
    lines.append("")

    # Executive summary table
    lines.append("## Executive Summary")
    lines.append("")
    lines.append(f"| Metric | Value |")
    lines.append(f"|--------|-------|")
    lines.append(f"| **App URL** | {s.app_url} |")
    lines.append(f"| **Run ID** | `{s.run_id[:8]}` |")
    lines.append(f"| **Verdict** | {s.verdict.upper()} |")
    lines.append(f"| **Total Tests** | {s.total_tests} |")
    lines.append(f"| **Passed** | {s.passed} |")
    lines.append(f"| **Failed** | {s.failed} |")
    lines.append(f"| **Healed** | {s.healed} |")
    lines.append(f"| **Pass Rate** | {s.pass_rate:.1f}% |")
    lines.append(f"| **Duration** | {s.duration_seconds:.1f}s |")
    lines.append(f"| **Cost** | ${s.total_cost_usd:.4f} |")
    lines.append("")

    # Discovery
    d = report.discovery
    if d.pages_crawled > 0:
        lines.append("## Discovery")
        lines.append("")
        lines.append(f"- **Pages crawled**: {d.pages_crawled}")
        lines.append(f"- **Flows detected**: {d.flows_detected}")
        if d.auth_detected:
            lines.append(f"- **Auth detected**: Yes (login: {d.login_url})")
        lines.append("")

    # Test Results
    if report.test_results:
        lines.append("## Test Results")
        lines.append("")
        lines.append("| Test | Status | Duration | Steps | Assertions |")
        lines.append("|------|--------|----------|-------|------------|")
        for r in report.test_results:
            icon = {"passed": "✅", "failed": "❌", "healed": "🔧"}.get(r.status, "⏳")
            name = r.test_name or r.test_id[:12]
            total_steps = r.steps_passed + r.steps_failed
            steps = f"{r.steps_passed}/{total_steps}" if total_steps else f"{len(r.steps)}"
            assertions = str(len(r.assertions)) if r.assertions else "—"
            lines.append(f"| {icon} {name} | {r.status} | {r.duration_seconds:.2f}s | {steps} | {assertions} |")
        lines.append("")

    # Test Scenarios
    scenarios = [r for r in report.test_results if r.steps or r.assertions]
    if scenarios:
        lines.append("### Test Scenarios")
        lines.append("")
        for r in scenarios:
            name = r.test_name or r.test_id[:12]
            lines.append(f"<details>")
            lines.append(f"<summary><strong>{name}</strong></summary>")
            lines.append("")
            if r.description:
                lines.append(f"> {r.description}")
                lines.append("")
            if r.steps:
                lines.append("**Steps:**")
                lines.append("")
                for i, st in enumerate(r.steps, 1):
                    value = f' `"{st.value}"`' if st.value else ""
                    lines.append(f"{i}. `{st.action}` → `{st.target}`{value}")
                lines.append("")
            if r.assertions:
                lines.append("**Assertions:**")
                lines.append("")
                for a in r.assertions:
                    target = f" → `{a.target}`" if a.target else ""
                    expected = f' = `"{a.expected}"`' if a.expected else ""
                    lines.append(f"- `{a.type}`{target}{expected}")
                lines.append("")
            if r.tags:
                lines.append(f"**Tags:** {', '.join(f'`{t}`' for t in r.tags)}")
                lines.append("")
            lines.append("</details>")
            lines.append("")

    # Failed test details
    failed = [r for r in report.test_results if r.status == "failed"]
    if failed:
        lines.append("### Failed Tests — Details")
        lines.append("")
        for r in failed:
            name = r.test_name or r.test_id[:12]
            lines.append(f"**{name}** (`{r.test_id[:8]}`)")
            lines.append(f"- Error: `{r.error_message}`")
            lines.append("")

    # App Map
    graph = report.exploration_graph
    if graph and graph.get("nodes"):
        nodes = graph["nodes"]
        edges = graph.get("edges", [])

        lines.append("## App Map")
        lines.append("")

        # Build Mermaid diagram
        lines.append("```mermaid")
        lines.append("graph TD")
        for node in nodes:
            safe_title = node.get("title", node.get("id", "")).replace('"', "'")
            lines.append(f'    {node["id"]}["{safe_title}"]')
        for edge in edges:
            action = edge.get("action", {})
            label = action.get("element_label", "") or action.get("type", "")
            safe_label = label.replace('"', "'")
            lines.append(
                f'    {edge["source_node_id"]} -->|"{safe_label}"| {edge["target_node_id"]}'
            )
        lines.append("```")
        lines.append("")

        # Node list with status/coverage
        lines.append("### Pages")
        lines.append("")
        lines.append("| Title | URL | Status | Coverage | Type | Depth |")
        lines.append("|-------|-----|--------|----------|------|-------|")
        for node in nodes:
            title = node.get("title", "")
            url = node.get("url", "")
            status = node.get("status", "unknown")
            coverage = node.get("exploration_coverage", 0.0)
            page_type = node.get("page_type", "")
            depth = node.get("depth", 0)
            lines.append(
                f"| {title} | {url} | {status} | {coverage * 100:.0f}% | {page_type} | {depth} |"
            )
        lines.append("")

        # Transitions
        if edges:
            node_title_map = {n.get("id", ""): n.get("title", n.get("id", "")) for n in nodes}
            lines.append("### Transitions")
            lines.append("")
            lines.append("| From | To | Action | Reliability |")
            lines.append("|------|----|--------|-------------|")
            for edge in edges:
                src = node_title_map.get(edge.get("source_node_id", ""), "?")
                tgt = node_title_map.get(edge.get("target_node_id", ""), "?")
                action = edge.get("action", {})
                label = action.get("element_label", "") or action.get("type", "")
                reliability = edge.get("reliability_score", 0.0)
                lines.append(f"| {src} | {tgt} | {label} | {reliability:.1f} |")
            lines.append("")

    # Healing
    if report.healing:
        lines.append("## Self-Healing")
        lines.append("")
        for h in report.healing:
            icon = "✅" if h.success else "❌"
            name = h.test_name or h.test_id[:12]
            lines.append(f"- {icon} **{name}**: {h.fix_applied}")
            if not h.success:
                lines.append(f"  - Original error: `{h.error_message}`")
        lines.append("")

    # AI Usage Summary
    if report.agent_trace:
        total_input = sum(a.input_tokens for a in report.agent_trace)
        total_output = sum(a.output_tokens for a in report.agent_trace)
        models_used = sorted({a.model for a in report.agent_trace if a.model})

        lines.append("## AI Usage")
        lines.append("")
        lines.append("| Metric | Value |")
        lines.append("|--------|-------|")
        lines.append(f"| **Total Input Tokens** | {total_input:,} |")
        lines.append(f"| **Total Output Tokens** | {total_output:,} |")
        lines.append(f"| **Total AI Cost** | ${report.cost.total_usd:.4f} |")
        if models_used:
            lines.append(f"| **Models Used** | {', '.join(f'`{m}`' for m in models_used)} |")
        lines.append("")

    # Agent trace
    if report.agent_trace:
        lines.append("## Agent Processing Trace")
        lines.append("")
        lines.append("| Agent | Phase | Model | Tokens (in/out) | Cost | Duration |")
        lines.append("|-------|-------|-------|-----------------|------|----------|")
        for a in report.agent_trace:
            icon = {"completed": "✅", "failed": "❌", "timed_out": "⏰", "skipped": "⏭️"}.get(a.status, "")
            model = f"`{a.model}`" if a.model else "—"
            tokens = f"{a.input_tokens:,}/{a.output_tokens:,}" if (a.input_tokens or a.output_tokens) else "—"
            lines.append(
                f"| {icon} {a.agent_name} | {a.phase} | {model} | {tokens} "
                f"| ${a.cost_usd:.4f} | {a.duration_seconds:.1f}s |"
            )
        lines.append("")

    # Cost breakdown
    if report.cost.agent_costs:
        lines.append("## Cost Breakdown")
        lines.append("")
        for agent, cost in sorted(report.cost.agent_costs.items(), key=lambda x: -x[1]):
            lines.append(f"- **{agent}**: ${cost:.4f}")
        lines.append(f"- **Total**: ${report.cost.total_usd:.4f}")
        lines.append("")

    lines.append("---")
    lines.append(f"*Generated by Skopaq at {report.generated_at}*")
    return "\n".join(lines)
