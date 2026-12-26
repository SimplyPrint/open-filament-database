"""The read-only Claude Code model pass and its schema validation."""

import json
import subprocess

import pytest

from ofd.review import model


def _schema(tmp_path):
    schema_file = tmp_path / "schema.json"
    schema_file.write_text(
        json.dumps(
            {
                "type": "object",
                "required": ["summary", "ok"],
                "properties": {"summary": {"type": "string"}, "ok": {"type": "boolean"}},
            }
        )
    )
    guidelines = tmp_path / "guidelines.md"
    guidelines.write_text("Follow the rules.")
    return schema_file, guidelines


def _call(tmp_path, stdout="", returncode=0, stderr="", **kwargs):
    schema_file, guidelines = _schema(tmp_path)
    calls = []

    def fake_run(cmd, **run_kwargs):
        calls.append((cmd, run_kwargs))
        if isinstance(stdout, Exception):
            raise stdout
        return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)

    kwargs.setdefault("model", "test-model")
    kwargs.setdefault("budget_usd", 1.5)
    kwargs.setdefault("guidelines", guidelines)
    kwargs.setdefault("schema_file", schema_file)
    return fake_run, calls, kwargs


def test_run_model_builds_the_restricted_read_only_command(monkeypatch, tmp_path):
    fake_run, calls, kwargs = _call(
        tmp_path,
        json.dumps(
            {
                "total_cost_usd": 0.12,
                "subtype": "success",
                "structured_output": {"summary": "s", "ok": True},
            }
        ),
    )
    monkeypatch.setattr(model.subprocess, "run", fake_run)

    result = model.run_model("the context", tmp_path, **kwargs)

    assert result.review == {"summary": "s", "ok": True}
    assert result.cost_usd == 0.12
    assert result.model == "test-model"
    cmd, run_kwargs = calls[0]
    schema_file, guidelines = kwargs["schema_file"], kwargs["guidelines"]
    assert cmd == [
        "claude",
        "-p",
        "--restricted",
        "--strict-mcp-config",
        "--tools",
        model.TOOLS,
        "--allowedTools",
        model.TOOLS,
        "--system-prompt-file",
        str(guidelines),
        "--json-schema",
        json.dumps(json.loads(schema_file.read_text())),
        "--max-budget-usd",
        "1.5",
        "--model",
        "test-model",
        "--output-format",
        "json",
    ]
    assert run_kwargs == {
        "cwd": tmp_path,
        "input": "the context",
        "capture_output": True,
        "text": True,
        "timeout": model.TIMEOUT_SECONDS,
    }


def test_run_model_parses_structured_output_from_the_result_string(monkeypatch, tmp_path):
    fake_run, _, kwargs = _call(
        tmp_path,
        json.dumps(
            {
                "subtype": "success",
                "result": json.dumps({"summary": "fallback", "ok": False}),
            }
        ),
    )
    monkeypatch.setattr(model.subprocess, "run", fake_run)

    result = model.run_model("ctx", tmp_path, **kwargs)

    assert result.review == {"summary": "fallback", "ok": False}
    assert result.cost_usd == 0.0


def test_run_model_reports_a_timeout(monkeypatch, tmp_path):
    fake_run, _, kwargs = _call(
        tmp_path, subprocess.TimeoutExpired("claude", model.TIMEOUT_SECONDS)
    )
    monkeypatch.setattr(model.subprocess, "run", fake_run)

    with pytest.raises(
        model.ModelError, match=f"model pass timed out after {model.TIMEOUT_SECONDS}s"
    ):
        model.run_model("ctx", tmp_path, **kwargs)


def test_run_model_reports_non_json_output_with_stderr(monkeypatch, tmp_path):
    fake_run, _, kwargs = _call(tmp_path, stdout="not json", stderr="boom", returncode=2)
    monkeypatch.setattr(model.subprocess, "run", fake_run)

    with pytest.raises(model.ModelError, match="claude exited 2: boom"):
        model.run_model("ctx", tmp_path, **kwargs)


@pytest.mark.parametrize("error", [{"is_error": True, "subtype": "success"}, {"subtype": "error"}])
def test_run_model_rejects_an_unsuccessful_run(monkeypatch, tmp_path, error):
    out = {"total_cost_usd": 0.5, "result": "failed", **error}
    fake_run, _, kwargs = _call(tmp_path, json.dumps(out))
    monkeypatch.setattr(model.subprocess, "run", fake_run)

    with pytest.raises(model.ModelError, match=r"model pass failed \("):
        model.run_model("ctx", tmp_path, **kwargs)


def test_run_model_rejects_a_result_without_structured_output(monkeypatch, tmp_path):
    fake_run, _, kwargs = _call(tmp_path, json.dumps({"subtype": "success", "result": "not json"}))
    monkeypatch.setattr(model.subprocess, "run", fake_run)

    with pytest.raises(model.ModelError, match="model returned no structured output"):
        model.run_model("ctx", tmp_path, **kwargs)


def test_run_model_rejects_output_that_does_not_match_the_schema(monkeypatch, tmp_path):
    fake_run, _, kwargs = _call(
        tmp_path,
        json.dumps({"subtype": "success", "structured_output": {"summary": "missing ok"}}),
    )
    monkeypatch.setattr(model.subprocess, "run", fake_run)

    with pytest.raises(model.ModelError, match=r"model output does not match schema\.json"):
        model.run_model("ctx", tmp_path, **kwargs)


def test_available_checks_for_the_claude_cli(monkeypatch):
    names = []

    def which(name):
        names.append(name)
        return "/usr/bin/claude"

    monkeypatch.setattr(model.shutil, "which", which)
    assert model.available() is True
    assert names == ["claude"]
    monkeypatch.setattr(model.shutil, "which", lambda name: None)
    assert model.available() is False
