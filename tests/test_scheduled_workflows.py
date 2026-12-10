"""Every job in a scheduled workflow must be opt-in per repository.

Forks inherit our workflows, crons included. A `schedule:` run only does work where
the repo variable OFD_SCHEDULED_JOBS is `on` (repo variables are not copied to
forks), so every job in a workflow with a `schedule:` trigger needs the gate below in
its `if:`, or must `needs` a job that has it (and not escape the skip with always()).
"""

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
GATE = "github.event_name != 'schedule' || vars.OFD_SCHEDULED_JOBS == 'on'"
# A job skipped because a job it needs was skipped still runs if its `if:` uses one of these.
ESCAPES = ("always()", "failure()", "cancelled()")


def _triggers(workflow: dict):
    # PyYAML (YAML 1.1) reads the bare key `on` as the boolean True.
    on = workflow.get("on", workflow.get(True))
    if isinstance(on, str):
        return {on}
    if isinstance(on, list):
        return set(on)
    return set(on or {})


def _has_gate(cond: str) -> bool:
    """True if `cond` is the gate, or the gate in parentheses ANDed with other terms.

    Mentioning the variable is not enough: `vars.OFD_SCHEDULED_JOBS == 'on' ||
    github.event_name == 'schedule'` still runs on every fork's schedule. So after
    taking out the gate, nothing may be ORed with it at the top level.
    """
    cond = " ".join(cond.split())
    if cond.startswith("${{") and cond.endswith("}}"):
        cond = cond[3:-2].strip()
    if cond == GATE:
        return True
    wrapped = f"({GATE})"
    if wrapped not in cond:
        return False
    rest, depth = cond.replace(wrapped, "true", 1), 0
    for i, ch in enumerate(rest):
        depth += {"(": 1, ")": -1}.get(ch, 0)
        if depth == 0 and rest.startswith("||", i):
            return False
    return True


def _scheduled_workflows():
    for path in sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")]):
        workflow = yaml.safe_load(path.read_text(encoding="utf-8"))
        if "schedule" in _triggers(workflow):
            yield path, workflow


def _ungated_jobs(workflow: dict) -> list[str]:
    jobs = workflow.get("jobs") or {}
    gated: dict[str, bool] = {}

    def is_gated(name: str, seen: frozenset = frozenset()) -> bool:
        if name in gated:
            return gated[name]
        job = jobs[name]
        cond = str(job.get("if", ""))
        needs = job.get("needs") or []
        if isinstance(needs, str):
            needs = [needs]
        result = _has_gate(cond) or (
            not any(e in cond for e in ESCAPES)
            and any(n in jobs and n not in seen and is_gated(n, seen | {name}) for n in needs)
        )
        gated[name] = result
        return result

    return [name for name in jobs if not is_gated(name)]


SCHEDULED = list(_scheduled_workflows())


@pytest.mark.parametrize(
    "cond,ok",
    [
        (GATE, True),
        (f"${{{{ {GATE} }}}}", True),
        (f"vars.X != '' && ({GATE})", True),
        (f"(a || b) && ({GATE}) && c", True),
        ("vars.OFD_SCHEDULED_JOBS == 'on'", False),
        ("vars.OFD_SCHEDULED_JOBS == 'on' || github.event_name == 'schedule'", False),
        (f"({GATE}) || always()", False),
        (f"{GATE} && vars.X != ''", False),
        ("", False),
    ],
)
def test_has_gate(cond, ok):
    assert _has_gate(cond) is ok


def test_finds_scheduled_workflows():
    # Guards against the glob or the `on:` parsing silently matching nothing.
    assert SCHEDULED, f"no scheduled workflows found in {WORKFLOWS}"


@pytest.mark.parametrize("path,workflow", SCHEDULED, ids=[p.name for p, _ in SCHEDULED])
def test_scheduled_jobs_are_opt_in(path, workflow):
    ungated = _ungated_jobs(workflow)
    assert not ungated, (
        f"{path.name} has a schedule: trigger, but job(s) {', '.join(ungated)} would run on "
        f"schedule in every fork. Add to each:\n"
        f"    if: {GATE}\n"
        f"or, alongside an existing condition, `... && ({GATE})` (never ORed with it).\n"
        f"See 'Scheduled workflows are opt-in' in .github/copilot-instructions.md."
    )
