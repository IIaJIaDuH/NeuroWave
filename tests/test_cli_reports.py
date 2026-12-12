"""Отчёты status/doctor: данные собираются отдельно от вывода."""

from __future__ import annotations

import json

import pytest

from neurowave import cli
from neurowave.cli import main
from neurowave.cli_commands import doctor
from neurowave.cli_commands.doctor import DoctorCheck, collect_doctor
from neurowave.cli_commands.playback import collect_status


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    monkeypatch.setenv("NEUROWAVE_KEYRING", "off")
    monkeypatch.setenv("NEUROWAVE_HOME", str(tmp_path))


def test_collect_doctor_matches_json_output(capsys, monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(doctor, "_probe_network", lambda host, port=443: (True, "ok"))
    checks = collect_doctor(None)
    capsys.readouterr()
    main(["--home", str(tmp_path), "--json", "doctor"])
    printed = json.loads(capsys.readouterr().out)
    assert all(isinstance(check, DoctorCheck) for check in checks)
    assert [c.name for c in checks] == [item["check"] for item in printed]
    assert [c.to_dict() for c in checks] == printed


def test_collect_status_prints_nothing_and_matches_json(capsys, tmp_path) -> None:
    args = cli.build_parser().parse_args(["status"])
    with cli._context(args) as ctx:
        report = collect_status(ctx)
    captured = capsys.readouterr()
    assert captured.out == "" and captured.err == ""
    main(["--home", str(tmp_path), "--json", "status"])
    assert report.data == json.loads(capsys.readouterr().out)
