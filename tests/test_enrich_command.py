"""Tests for the ``ofd enrich`` command."""

import argparse
import json
from types import SimpleNamespace

from ofd.commands import enrich
from ofd.commands.enrich import register_subcommand, run_enrich, run_gaps
from ofd.enrich.run import DEFAULT_LIMIT
from ofd.review.model import DEFAULT_BUDGET_USD, DEFAULT_MODEL


def parse(*argv):
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command")
    register_subcommand(subparsers)
    return parser.parse_args(["enrich", *argv])


def test_parser_gaps_defaults_and_options():
    args = parse("gaps", "--brand", "acme")
    assert args.func is run_gaps
    assert args.action == "gaps"
    assert (args.brand, args.limit, args.no_sustainability) == (
        "acme",
        DEFAULT_LIMIT,
        False,
    )

    args = parse("gaps", "--brand", "acme", "--limit", "3", "--no-sustainability")
    assert (args.limit, args.no_sustainability) == (3, True)


def test_parser_run_defaults_and_options():
    args = parse("run", "--brand", "acme")
    assert args.func is run_enrich
    assert args.action == "run"
    assert (args.brand, args.limit, args.model, args.budget) == (
        "acme",
        DEFAULT_LIMIT,
        DEFAULT_MODEL,
        DEFAULT_BUDGET_USD,
    )
    assert (args.dry_run, args.no_sustainability) == (False, False)
    assert args.report is None and args.pr_body is None

    args = parse(
        "run",
        "--brand",
        "acme",
        "--limit",
        "4",
        "--model",
        "test/model",
        "--budget",
        "1.5",
        "--dry-run",
        "--no-sustainability",
        "--report",
        "report.json",
        "--pr-body",
        "body.md",
    )
    assert (args.limit, args.model, args.budget) == (4, "test/model", 1.5)
    assert (args.dry_run, args.no_sustainability) == (True, True)
    assert str(args.report) == "report.json"
    assert str(args.pr_body) == "body.md"


def test_run_gaps_prints_claim_note_and_gap_lines(monkeypatch, capsys):
    reader = object()
    stats = object()
    calls = {}

    def fake_reader(root, ref):
        calls["reader_call"] = (root, ref)
        return reader

    def fake_stats(value):
        calls["stats_arg"] = value
        return stats

    monkeypatch.setattr(enrich, "TreeReader", fake_reader)
    monkeypatch.setattr(enrich, "MaterialStats", fake_stats)
    monkeypatch.setattr(enrich, "claimed_by", lambda root, brand: ["Alice", "Bob"])

    def fake_brand_gaps(root, brand, stats_arg, limit, *, sustainability, claimed):
        calls.update(
            root=root,
            brand=brand,
            stats=stats_arg,
            limit=limit,
            sustainability=sustainability,
            claimed=claimed,
        )
        return [
            SimpleNamespace(
                label="Nozzle temperature",
                missing=["max_print_temperature"],
                recheck=["print_temperature"],
            ),
            SimpleNamespace(label="Color", missing=[], recheck=[]),
        ]

    monkeypatch.setattr(enrich, "brand_gaps", fake_brand_gaps)
    args = argparse.Namespace(brand="acme", limit=5, no_sustainability=True)

    assert run_gaps(args) == 0
    assert capsys.readouterr().out.splitlines() == [
        "Claimed by Alice, Bob: template values are not re-checked.",
        "Nozzle temperature: max_print_temperature (recheck print_temperature)",
        "Color: -",
    ]
    assert calls["reader_call"] == (enrich.project_root, "HEAD")
    assert calls["stats_arg"] is reader
    assert calls["root"] == enrich.project_root
    assert calls["brand"] == "acme"
    assert calls["stats"] is stats
    assert calls["limit"] == 5
    assert calls["sustainability"] is False
    assert calls["claimed"] is True


def test_run_gaps_without_claims_or_gaps(monkeypatch, capsys):
    monkeypatch.setattr(enrich, "TreeReader", lambda root, ref: object())
    monkeypatch.setattr(enrich, "MaterialStats", lambda value: object())
    monkeypatch.setattr(enrich, "claimed_by", lambda root, brand: [])
    calls = {}

    def fake_brand_gaps(root, brand, stats, limit, *, sustainability, claimed):
        calls.update(sustainability=sustainability, claimed=claimed)
        return []

    monkeypatch.setattr(enrich, "brand_gaps", fake_brand_gaps)
    args = argparse.Namespace(brand="acme", limit=1, no_sustainability=False)

    assert run_gaps(args) == 0
    assert capsys.readouterr().out == ""
    assert calls == {"sustainability": True, "claimed": False}


def _enrich_args(**overrides):
    values = {
        "brand": "acme",
        "limit": 2,
        "model": "test/model",
        "budget": 1.25,
        "dry_run": False,
        "no_sustainability": False,
        "report": None,
        "pr_body": None,
    }
    values.update(overrides)
    return argparse.Namespace(**values)


def test_run_enrich_writes_report_and_prints_pr_body(tmp_path, monkeypatch, capsys):
    report = {"model": {"error": None}, "changed": []}
    calls = {}

    def fake_enrich(root, brand, **kwargs):
        calls.update(root=root, brand=brand, **kwargs)
        return report

    monkeypatch.setattr(enrich, "enrich_brand", fake_enrich)
    body_args = []

    def fake_pr_body(value):
        body_args.append(value)
        return "PR BODY"

    monkeypatch.setattr(enrich, "pr_body", fake_pr_body)
    report_path = tmp_path / "report.json"
    args = _enrich_args(
        dry_run=True,
        no_sustainability=True,
        report=report_path,
    )

    assert run_enrich(args) == 0
    assert json.loads(report_path.read_text(encoding="utf-8")) == report
    assert body_args == [report]
    assert capsys.readouterr().out == "PR BODY\n"
    assert calls == {
        "root": enrich.project_root,
        "brand": "acme",
        "limit": 2,
        "model": "test/model",
        "budget_usd": 1.25,
        "write": False,
        "research_sustainability": False,
    }


def test_run_enrich_writes_pr_body_file_instead_of_printing(tmp_path, monkeypatch, capsys):
    report = {"model": {}, "changed": []}
    monkeypatch.setattr(enrich, "enrich_brand", lambda *a, **k: report)
    body_args = []

    def fake_pr_body(value):
        body_args.append(value)
        return "PR BODY"

    monkeypatch.setattr(enrich, "pr_body", fake_pr_body)
    body_path = tmp_path / "body.md"

    assert run_enrich(_enrich_args(pr_body=body_path)) == 0
    assert body_args == [report]
    assert body_path.read_text(encoding="utf-8") == "PR BODY"
    assert capsys.readouterr().out == ""


def test_run_enrich_reports_value_error(monkeypatch, capsys, tmp_path):
    def fail(*args, **kwargs):
        raise ValueError("brand not found")

    monkeypatch.setattr(enrich, "enrich_brand", fail)
    report_path = tmp_path / "report.json"

    assert run_enrich(_enrich_args(report=report_path)) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.strip() == "Error: brand not found"
    assert not report_path.exists()


def test_run_enrich_reports_model_error(monkeypatch, capsys):
    report = {"model": {"error": "rate limited"}}
    monkeypatch.setattr(enrich, "enrich_brand", lambda *a, **k: report)
    body_args = []

    def fake_pr_body(value):
        body_args.append(value)
        return "PR BODY"

    monkeypatch.setattr(enrich, "pr_body", fake_pr_body)

    assert run_enrich(_enrich_args()) == 1
    assert body_args == [report]
    captured = capsys.readouterr()
    assert captured.out == "PR BODY\n"
    assert "::error title=Enrichment::Model pass failed for acme: rate limited" in captured.err
