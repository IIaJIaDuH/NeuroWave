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


# --- A4: doctor учитывает провайдера и место под кеш (BE-01) ----------------------
GB = 1024**3


def _without_mpv(monkeypatch: pytest.MonkeyPatch) -> None:
    real_which = doctor.shutil.which
    monkeypatch.setattr(
        doctor.shutil, "which", lambda name, *a, **kw: None if name == "mpv" else real_which(name, *a, **kw)
    )


def _row(checks: list[DoctorCheck], name: str) -> DoctorCheck:
    return next(check for check in checks if check.name == name)


def test_spotify_without_mpv_is_ok_remote_control(monkeypatch) -> None:
    from neurowave.providers import get_spec

    _without_mpv(monkeypatch)
    monkeypatch.setattr(doctor, "_probe_network", lambda host, port=443: (True, "ok"))
    checks = collect_doctor("spotify")
    mpv = _row(checks, "mpv")
    assert mpv.ok is True
    assert mpv.detail == f"не нужен: {get_spec('spotify').info.title} — пульт"


def test_yandex_without_mpv_still_fails_with_hint(monkeypatch) -> None:
    _without_mpv(monkeypatch)
    monkeypatch.setattr(doctor, "_probe_network", lambda host, port=443: (True, "ok"))
    mpv = _row(collect_doctor("yandex"), "mpv")
    assert mpv.ok is False
    assert mpv.detail == "sudo apt install mpv"


def test_doctor_row_order_is_unchanged(monkeypatch) -> None:
    monkeypatch.setattr(doctor, "_probe_network", lambda host, port=443: (True, "ok"))
    names = [check.name for check in collect_doctor("yandex")]
    assert names[:5] == ["Python ≥ 3.10", "mpv", "keyring", "Каталоги XDG", "Конфигурация"]
    assert names[-3:] == ["Провайдер", "Токен", "Сеть до API"]
    assert names.index("Провайдер") < names.index("Токен")


def test_low_disk_space_adds_last_cache_row(monkeypatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(doctor, "_probe_network", lambda host, port=443: (True, "ok"))
    monkeypatch.setattr(
        doctor.shutil, "disk_usage", lambda path: SimpleNamespace(total=10 * GB, used=9 * GB, free=GB)
    )
    checks = collect_doctor("yandex")
    last = checks[-1]
    assert last.name == "Место для кеша"
    assert last.ok is False
    assert last.detail == "свободно 1 ГБ — меньше квоты кеша 2 ГБ"


def test_enough_disk_space_has_no_cache_row(monkeypatch) -> None:
    from types import SimpleNamespace

    monkeypatch.setattr(doctor, "_probe_network", lambda host, port=443: (True, "ok"))
    monkeypatch.setattr(
        doctor.shutil, "disk_usage", lambda path: SimpleNamespace(total=100 * GB, used=0, free=50 * GB)
    )
    assert "Место для кеша" not in [check.name for check in collect_doctor("yandex")]
