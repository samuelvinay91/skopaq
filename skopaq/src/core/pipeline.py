"""Linear pipeline orchestrator — Discover → Generate → Execute → Heal → Report."""
import structlog
from datetime import datetime, timezone

from src.agents.auto_discovery import AutoDiscoveryAgent
from src.agents.test_planner import TestPlannerAgent
from src.agents.ui_tester import UITesterAgent
from src.agents.api_tester import APITesterAgent
from src.agents.self_healer import SelfHealerAgent
from src.storage.models import PipelineRun, TestResult, TestStatus, HealingRecord

logger = structlog.get_logger()


class Pipeline:
    """Fixed-order pipeline: discover → plan → execute → heal."""

    def __init__(self, api_key: str | None = None, max_heal_attempts: int = 3):
        self.api_key = api_key
        self.max_heal_attempts = max_heal_attempts

    async def run(self, app_url: str, *, framework: str | None = None) -> PipelineRun:
        run = PipelineRun(app_url=app_url, status="running")
        logger.info("pipeline_start", app_url=app_url, run_id=run.id)

        try:
            # Stage 1: Discover
            discovery_agent = AutoDiscoveryAgent(api_key=self.api_key)
            run.discovery = await discovery_agent.discover(app_url)

            # Stage 2: Generate test specs
            planner = TestPlannerAgent(api_key=self.api_key)
            run.test_specs = await planner.plan(run.discovery.to_dict())

            # Stage 3: Execute tests
            ui_tester = UITesterAgent(api_key=self.api_key)
            api_tester = APITesterAgent(api_key=self.api_key)

            for spec in run.test_specs:
                is_api = any(s.action in ("get", "post", "put", "delete", "patch") for s in spec.steps)
                tester = api_tester if is_api else ui_tester
                result = await tester.run_test(spec)
                run.results.append(result)

            # Stage 4: Heal failed tests
            failed = [(i, r) for i, r in enumerate(run.results) if r.status == TestStatus.FAILED]
            if failed:
                healer = SelfHealerAgent(api_key=self.api_key)
                for idx, result in failed:
                    spec = run.test_specs[idx]
                    for attempt in range(1, self.max_heal_attempts + 1):
                        healed_spec = await healer.heal(spec, result)
                        if healed_spec is None:
                            break
                        is_api = any(s.action in ("get", "post", "put", "delete", "patch") for s in healed_spec.steps)
                        tester = api_tester if is_api else ui_tester
                        new_result = await tester.run_test(healed_spec)
                        run.healing_records.append(HealingRecord(
                            test_id=spec.id,
                            failure_type="auto",
                            error_message=result.error_message or "",
                            fix_applied="healed",
                            success=new_result.status == TestStatus.PASSED,
                            attempt=attempt,
                        ))
                        if new_result.status == TestStatus.PASSED:
                            new_result.healed = True
                            run.results[idx] = new_result
                            run.test_specs[idx] = healed_spec
                            break
                        result = new_result

            run.status = "completed"
            run.completed_at = datetime.now(timezone.utc)
        except Exception as e:
            logger.error("pipeline_failed", run_id=run.id, error=str(e))
            run.status = "failed"
            run.completed_at = datetime.now(timezone.utc)

        logger.info("pipeline_complete", run_id=run.id, passed=run.passed, failed=run.failed, healed=run.healed)
        return run
