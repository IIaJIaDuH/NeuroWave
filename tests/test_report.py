"""WO-08b (часть A): обезличивание и архив отчёта для баг-репорта."""

from __future__ import annotations

import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path

import pytest

from neurowave.config import Settings
from neurowave.logs import forget_secrets, register_secret
from neurowave.report import (
    Anonymizer,
    build_report,
    log_files,
    queue_summary,
    settings_summary,
    write_report_archive,
)

HOME = "/home/ivan-petrov"
MUSIC = "/home/ivan-petrov/Music"
NOW = datetime(2026, 12, 12, 10, 30, 5, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _clean_secrets():
    yield
    forget_secrets()


def _anon(**overrides) -> Anonymizer:
    values = {"home": HOME, "user": "ivan-petrov", "music_dir": MUSIC}
    values.update(overrides)
    return Anonymizer(**values)


# --- Anonymizer ---------------------------------------------------------------


def test_anonymizer_masks_tokens() -> None:
    text = "ответ: y0_AgAAAAAbcdefghijklmnopqrstuv и Authorization: OAuth y0_AgAAAAAzzzzzzzzzzzzzzzz"
    out = _anon()(text)
    assert "y0_AgAAAA" not in out
    assert "zzzzzzzz" not in out


def test_anonymizer_masks_registered_secret() -> None:
    register_secret("plain-secret-value")
    assert "plain-secret-value" not in _anon()("сырой ответ: plain-secret-value!")


def test_music_file_path_is_hidden_with_its_name() -> None:
    out = _anon()(f"играет {MUSIC}/Artist - Song.flac")
    assert "Artist" not in out
    assert "Song" not in out
    assert "ivan-petrov" not in out
    assert "<папка музыки>/…" in out


def test_music_file_url_percent_encoded_is_hidden() -> None:
    out = _anon()("open file:///home/ivan-petrov/Music/A%20B.mp3 failed")
    assert "A%20B" not in out
    assert "mp3" not in out
    assert "ivan-petrov" not in out


def test_music_dir_with_space_in_url_is_hidden() -> None:
    anon = _anon(music_dir="/home/ivan-petrov/My Music")
    out = anon("file:///home/ivan-petrov/My%20Music/Secret%20Track.flac")
    assert "Secret" not in out
    assert "My" not in out


def test_home_outside_music_becomes_tilde() -> None:
    out = _anon()("лог: /home/ivan-petrov/Documents/notes.txt")
    assert out == "лог: ~/Documents/notes.txt"


def test_username_as_word_is_replaced() -> None:
    out = _anon(home="/srv/data")("пользователь ivan-petrov вошёл")
    assert "ivan-petrov" not in out
    assert "<пользователь>" in out


def test_short_username_does_not_touch_ordinary_text() -> None:
    anon = _anon(home="/srv/data", user="ab", music_dir=None)
    text = "ab test: ab and abc"
    assert anon(text) == text


def test_empty_music_dir_is_ignored() -> None:
    assert _anon(music_dir=None)("x /home/ivan-petrov/Music/a.mp3") == "x ~/Music/a.mp3"


# --- settings_summary ---------------------------------------------------------


SETTINGS_KEYS = {
    "provider",
    "audio_backend",
    "volume",
    "repeat",
    "shuffle",
    "cache_quota_gb",
    "cache_ttl_days",
    "dsp_profile",
    "custom_profiles",
    "audio_output",
    "local_music_dir",
    "reduced_motion",
    "autoplay_wave_feedback",
}


def test_settings_summary_has_exact_whitelist() -> None:
    summary = settings_summary(Settings())
    assert set(summary) == SETTINGS_KEYS


def test_settings_summary_bluetooth_output_has_no_mac() -> None:
    settings = Settings(audio_output="pulse/bluez_output.AA_BB_CC_DD_EE_FF.1")
    summary = settings_summary(settings)
    assert summary["audio_output"] == "bluetooth"
    assert "AA_BB" not in json.dumps(summary, ensure_ascii=False)


def test_settings_summary_auto_output() -> None:
    assert settings_summary(Settings(audio_output=""))["audio_output"] == "auto"


def test_settings_summary_custom_profile_is_generic() -> None:
    summary = settings_summary(Settings(dsp_profile="my-secret-profile"))
    assert summary["dsp_profile"] == "свой"
    assert "my-secret-profile" not in json.dumps(summary, ensure_ascii=False)


def test_settings_summary_builtin_profile_id_is_kept() -> None:
    assert settings_summary(Settings(dsp_profile="hifi"))["dsp_profile"] == "hifi"


def test_settings_summary_profiles_only_count_and_music_only_flag() -> None:
    settings = Settings(
        local_music_dir=MUSIC,
        custom_profiles=[{"id": "vocal-boost", "name": "Мой голос"}],
    )
    summary = settings_summary(settings)
    assert summary["custom_profiles"] == 1
    assert summary["local_music_dir"] is True
    dumped = json.dumps(summary, ensure_ascii=False)
    assert "ivan-petrov" not in dumped
    assert "vocal-boost" not in dumped
    assert "Мой голос" not in dumped
    assert settings_summary(Settings())["local_music_dir"] is False


# --- queue_summary ------------------------------------------------------------


def _queue_payload() -> dict:
    return {
        "items": [
            {"id": "123", "title": "Секретная песня", "artists": ["Артист Икс"], "provider": "yandex",
             "url": "https://music.yandex.ru/track/123"},
            {"id": "456", "title": "Вторая", "artists": [], "provider": "yandex"},
            {"id": f"{MUSIC}/Artist - Song.flac", "title": "Song", "artists": ["Artist"], "provider": "local"},
        ],
        "position": 1,
        "repeat": "all",
        "shuffle": True,
        "history": ["yandex:123"],
    }


def test_queue_summary_counts_only() -> None:
    summary = queue_summary(_queue_payload())
    assert summary == {
        "available": True,
        "tracks": 3,
        "position": 1,
        "repeat": "all",
        "shuffle": True,
        "providers": {"yandex": 2, "local": 1},
        "history": 1,
    }


def test_queue_summary_has_no_titles_or_ids() -> None:
    dumped = json.dumps(queue_summary(_queue_payload()), ensure_ascii=False)
    for leak in ("Секретная", "Артист", "Вторая", "123", "456", "Song", "Artist", "ivan-petrov", "music.yandex"):
        assert leak not in dumped


@pytest.mark.parametrize("payload", [None, "мусор", 42, {"items": "не список"}])
def test_queue_summary_without_data(payload) -> None:
    assert queue_summary(payload) == {"available": False}


def test_queue_summary_unknown_provider_bucket() -> None:
    summary = queue_summary({"items": [{"id": "1", "provider": "Ивановы Треки!"}, {"id": "2"}]})
    assert summary["providers"] == {"unknown": 2}


# --- build_report -------------------------------------------------------------


def test_build_report_scrubs_detail_and_notes() -> None:
    anon = _anon()
    report = build_report(
        version="0.9.0",
        provider={"id": "yandex", "title": "Яндекс", "has_token": True, "capabilities": ["play"]},
        settings=settings_summary(Settings()),
        queue=queue_summary(None),
        checks=[{"check": "каталог", "ok": False, "detail": f"{HOME}/.config/neurowave"}],
        notes=[f"файл {MUSIC}/a.flac не читается"],
        anonymize=anon,
        now=NOW,
    )
    assert report["format"] == 1
    assert report["created"].startswith("2026-12-12T10:30:05")
    assert report["doctor"] == [{"check": "каталог", "ok": False, "detail": "~/.config/neurowave"}]
    dumped = json.dumps(report, ensure_ascii=False)
    assert "ivan-petrov" not in dumped
    assert "a.flac" not in dumped


# --- log_files ----------------------------------------------------------------


def test_log_files_lists_existing_in_order(tmp_path: Path) -> None:
    (tmp_path / "neurowave.log").write_text("a", encoding="utf-8")
    (tmp_path / "neurowave.log.2").write_text("c", encoding="utf-8")
    (tmp_path / "neurowave.log.1").write_text("b", encoding="utf-8")
    assert log_files(tmp_path) == [
        tmp_path / "neurowave.log",
        tmp_path / "neurowave.log.1",
        tmp_path / "neurowave.log.2",
    ]


def test_log_files_missing_dir_is_empty(tmp_path: Path) -> None:
    assert log_files(tmp_path / "нет") == []


# --- write_report_archive -----------------------------------------------------


def _make_logs(log_dir: Path) -> None:
    log_dir.mkdir(parents=True)
    (log_dir / "neurowave.log").write_text(
        "\n".join(
            [
                "сбой токен y0_AgAAAAAbcdefghijklmnopqrstuv",
                f"файл {MUSIC}/Artist - Song.flac",
                "GET https://cdn.test/get?sign=SIGNED-VALUE&ts=1",
                f"дом {HOME}/Documents/x.txt, пользователь ivan-petrov",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    (log_dir / "neurowave.log.1").write_text(
        "Authorization: Bearer BQDxyz123456789\n", encoding="utf-8"
    )


def _build(anon: Anonymizer, **extra) -> dict:
    return build_report(
        version="0.9.0",
        provider={"id": "yandex", "title": "Яндекс", "has_token": True, "capabilities": []},
        settings=settings_summary(Settings(local_music_dir=MUSIC)),
        queue=queue_summary({"items": [{"id": "1", "title": "Секретная песня", "provider": "yandex"}]}),
        checks=[{"check": "журнал", "ok": True, "detail": "ок"}],
        notes=[],
        anonymize=anon,
        now=NOW,
    )


def test_archive_contents_and_privacy(tmp_path: Path) -> None:
    import zipfile

    log_dir = tmp_path / "state"
    _make_logs(log_dir)
    anon = _anon(home=HOME)
    archive = write_report_archive(tmp_path / "reports", _build(anon), log_files(log_dir), anon, NOW)

    assert archive.name == "neurowave-report-20261212-103005.zip"
    assert stat.S_IMODE(os.stat(archive).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(archive.parent).st_mode) == 0o700

    with zipfile.ZipFile(archive) as zf:
        names = set(zf.namelist())
        assert names == {"report.json", "README.txt", "logs/neurowave.log", "logs/neurowave.log.1"}
        blobs = {name: zf.read(name).decode("utf-8") for name in names}

    everything = "\n".join(blobs.values())
    for leak in (
        "y0_AgAAAA",
        "BQDxyz",
        "SIGNED-VALUE",
        "Artist",
        "Song",
        "Секретная песня",
        "ivan-petrov",
        HOME,
        "/home/",
    ):
        assert leak not in everything, leak
    assert "~/Documents/x.txt" in blobs["logs/neurowave.log"]
    assert json.loads(blobs["report.json"])["format"] == 1
    assert "Что внутри" in blobs["README.txt"]


def test_archive_name_collision_gets_suffix(tmp_path: Path) -> None:
    anon = _anon()
    report = _build(anon)
    first = write_report_archive(tmp_path, report, [], anon, NOW)
    second = write_report_archive(tmp_path, report, [], anon, NOW)
    third = write_report_archive(tmp_path, report, [], anon, NOW)
    assert first.name == "neurowave-report-20261212-103005.zip"
    assert second.name == "neurowave-report-20261212-103005-2.zip"
    assert third.name == "neurowave-report-20261212-103005-3.zip"
    assert all(path.exists() for path in (first, second, third))


def test_failed_write_leaves_no_temp_files(tmp_path: Path) -> None:
    anon = _anon()
    target = tmp_path / "reports"
    bad = _build(anon)
    bad["unserializable"] = object()  # json.dumps упадёт уже после создания временного файла
    with pytest.raises(TypeError):
        write_report_archive(target, bad, [], anon, NOW)
    assert list(target.iterdir()) == []


def test_success_leaves_only_archive(tmp_path: Path) -> None:
    anon = _anon()
    target = tmp_path / "reports"
    archive = write_report_archive(target, _build(anon), [], anon, NOW)
    assert sorted(p.name for p in target.iterdir()) == [archive.name]


# --- оркестратор: ключи локальных треков — это пути внутри папки музыки ------------
def test_local_track_key_is_hidden() -> None:
    out = _anon()("предзагрузка local:Artist/Album/Secret Song.flac не удалась: OSError")
    assert "Artist" not in out
    assert "Secret" not in out
    assert "local:<файл>" in out


def test_local_word_with_space_is_ordinary_text() -> None:
    text = "провайдер local: файлы на диске"
    assert _anon()(text) == text
