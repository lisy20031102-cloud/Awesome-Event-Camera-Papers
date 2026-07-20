"""Static contracts for repository automation.

GitHub Actions uses YAML 1.2 semantics for the ``on`` key while PyYAML's
default loader follows YAML 1.1.  ``BaseLoader`` retains that key as a string
and lets these tests inspect workflows without executing them.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, cast

import yaml  # type: ignore[import-untyped]


ROOT = Path(__file__).resolve().parents[2]


def _workflow(name: str) -> Mapping[str, Any]:
    payload = yaml.load(
        (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8"),
        Loader=yaml.BaseLoader,
    )
    assert isinstance(payload, dict)
    return cast(Mapping[str, Any], payload)


def _run_steps(workflow: Mapping[str, Any]) -> str:
    jobs = workflow["jobs"]
    assert isinstance(jobs, Mapping)
    commands: list[str] = []
    for job in jobs.values():
        assert isinstance(job, Mapping)
        steps = job.get("steps", [])
        assert isinstance(steps, list)
        for step in steps:
            if isinstance(step, Mapping) and isinstance(step.get("run"), str):
                commands.append(step["run"])
    return "\n".join(commands)


def _step(workflow: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    jobs = workflow["jobs"]
    assert isinstance(jobs, Mapping)
    update = jobs["update"]
    assert isinstance(update, Mapping)
    steps = update["steps"]
    assert isinstance(steps, list)
    for step in steps:
        if isinstance(step, Mapping) and step.get("name") == name:
            return step
    raise AssertionError(f"missing workflow step: {name}")


def test_ci_checks_pull_requests_and_generated_outputs() -> None:
    workflow = _workflow("ci.yml")

    triggers = workflow["on"]
    assert isinstance(triggers, Mapping)
    assert "pull_request" in triggers
    assert "concurrency" in workflow

    commands = _run_steps(workflow)
    assert "ruff check" in commands
    assert "mypy src" in commands
    assert "pytest" in commands
    assert "event-papers validate" in commands
    assert "event-papers render" in commands
    assert "git diff --exit-code" in commands


def test_monthly_update_uses_beijing_schedule_and_pr_only() -> None:
    workflow = _workflow("monthly-update.yml")
    contents = (ROOT / ".github" / "workflows" / "monthly-update.yml").read_text(encoding="utf-8")

    triggers = workflow["on"]
    assert isinstance(triggers, Mapping)
    assert "workflow_dispatch" in triggers
    schedule = triggers["schedule"]
    assert isinstance(schedule, list)
    assert {entry["cron"] for entry in schedule if isinstance(entry, Mapping)} == {"17 1 1 * *"}

    assert workflow["permissions"] == {
        "contents": "write",
        "issues": "write",
        "pull-requests": "write",
    }
    commands = _run_steps(workflow)
    assert "Asia/Shanghai" in commands
    assert "event-papers update --from-year 2024" in commands
    assert "event-papers validate" in commands
    assert "event-papers render" in commands
    assert "automation/papers-" in commands
    assert "gh pr create" in commands
    assert "auto-merge" not in commands.casefold()
    assert "automated-update" in commands
    assert "GH_TOKEN: ${{ github.token }}" in contents
    assert "ref: ${{ github.event.repository.default_branch }}" in contents
    assert "BASE_REF: ${{ github.event.repository.default_branch }}" in contents
    assert '--base "$BASE_REF"' in commands
    assert "origin/$BASE_REF" in commands
    assert "--force" in commands
    assert "gh label create" in commands
    assert '--add-label "automated-update"' in commands
    assert "--base main" not in commands
    assert "ref: main" not in contents

    upsert = _step(workflow, "Create or refresh the monthly pull request report")
    assert "if" not in upsert
    upsert_command = upsert["run"]
    assert isinstance(upsert_command, str)
    assert 'if [ -z "$pr_number" ]; then' in upsert_command
    assert 'if [ "$CHANGED" != "true" ]; then' in upsert_command
    assert upsert_command.index("gh pr list") < upsert_command.index('if [ -z "$pr_number" ]')
    assert "gh pr create" in upsert_command
    assert "gh pr edit" in upsert_command

    commit = _step(workflow, "Commit generated changes")
    commit_command = commit["run"]
    assert isinstance(commit_command, str)
    assert "git push" not in commit_command
    assert "git rebase" not in commit_command

    push = _step(workflow, "Rebase and push generated changes")
    assert push["if"] == "steps.changes.outputs.changed == 'true'"
    push_command = push["run"]
    assert isinstance(push_command, str)
    assert 'git rebase "origin/$BASE_REF"' in push_command
    assert "git push --force-with-lease" in push_command


def test_link_check_is_manual_and_monthly_without_data_writes() -> None:
    workflow = _workflow("link-check.yml")

    triggers = workflow["on"]
    assert isinstance(triggers, Mapping)
    assert "workflow_dispatch" in triggers
    schedule = triggers["schedule"]
    assert isinstance(schedule, list)
    assert {entry["cron"] for entry in schedule if isinstance(entry, Mapping)} == {"17 1 1 * *"}

    commands = _run_steps(workflow)
    assert "event-papers link-check" in commands
    assert "event-papers update" not in commands


def test_local_quality_hooks_cover_ruff_and_validation() -> None:
    hooks = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    makefile = (ROOT / "Makefile").read_text(encoding="utf-8")

    assert "ruff" in hooks
    assert "event-papers validate" in hooks
    for target in ("install", "format", "lint", "test", "validate", "check"):
        assert f"{target}:" in makefile
