from __future__ import annotations

import logging
from pathlib import Path

import pytest

from frigate_squawk.config import ConfigError, load_config

VALID = """
dry_run: false
cooldown_seconds: 30
cameras:
  front:
    type: reolink
    zones: [yard]
    options:
      host: 192.0.2.10
      channel: 1
      username: admin
      password_env: CAM_PW
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "c.yml"
    path.write_text(text)
    return path


def test_load_valid_and_defaults(tmp_path: Path) -> None:
    config = load_config(write(tmp_path, VALID))
    assert config.dry_run is False
    assert config.cooldown_seconds == 30
    assert config.mqtt.topic == "frigate/reviews"
    camera = config.cameras["front"]
    assert camera.zones == ["yard"]
    assert camera.labels == []
    assert camera.capability.value == "siren"
    assert camera.options["channel"] == 1
    assert camera.secret_envs() == ["CAM_PW"]


def test_example_config_loads() -> None:
    config = load_config(Path(__file__).parent.parent / "config.example.yml")
    assert config.dry_run is True
    assert "front_door" in config.cameras


def test_dry_run_defaults_to_true(tmp_path: Path) -> None:
    text = VALID.replace("dry_run: false\n", "")
    assert load_config(write(tmp_path, text)).dry_run is True


def test_path_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SQUAWK_CONFIG", str(write(tmp_path, VALID)))
    assert "front" in load_config().cameras


def test_plaintext_password_is_rejected_without_echoing_it(tmp_path: Path) -> None:
    text = VALID.replace("password_env: CAM_PW", "password_env: CAM_PW\n      password: hunter2")
    with pytest.raises(ConfigError) as err:
        load_config(write(tmp_path, text))
    assert "hunter2" not in str(err.value)
    assert "password" in str(err.value)  # the field name is fine


def test_plaintext_mqtt_password_is_not_echoed(tmp_path: Path) -> None:
    text = VALID + "mqtt:\n  password: hunter2\n"
    with pytest.raises(ConfigError) as err:
        load_config(write(tmp_path, text))
    assert "hunter2" not in str(err.value)


def test_yaml_error_does_not_quote_the_source(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as err:
        load_config(write(tmp_path, "password: hunter2\na: [unclosed\n"))
    assert "hunter2" not in str(err.value)


def test_missing_file_and_bad_yaml(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(tmp_path / "nope.yml")
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, "a: [unclosed"))


def test_requires_a_camera_and_an_input(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, "cameras: {}"))
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, VALID + "mqtt: {enabled: false}\nhttp: {enabled: false}\n"))


def test_unknown_camera_type_fails_at_load(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"unknown camera type 'tapo' \(known: reolink\)"):
        load_config(write(tmp_path, VALID.replace("type: reolink", "type: tapo")))


def test_unsupported_capability_fails_at_load(tmp_path: Path) -> None:
    text = VALID.replace("type: reolink", "type: reolink\n    capability: tts")
    with pytest.raises(ConfigError, match="does not support capability 'tts'"):
        load_config(write(tmp_path, text))


def test_bad_backend_options_fail_at_load(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"options: username: "):
        load_config(write(tmp_path, VALID.replace("username: admin", "username: ''")))
    with pytest.raises(ConfigError, match=r"options: passwd: "):
        load_config(write(tmp_path, VALID + "      passwd: x\n"))


def test_old_flat_reolink_fields_are_rejected(tmp_path: Path) -> None:
    flat = "cameras:\n  front:\n    type: reolink\n    host: 192.0.2.10\n"
    with pytest.raises(ConfigError, match=r"front\.host"):
        load_config(write(tmp_path, flat))


def test_cooldown_must_be_at_least_one_second(tmp_path: Path) -> None:
    for bad in ("0", "0.5", "-3"):
        text = VALID.replace("cooldown_seconds: 30", f"cooldown_seconds: {bad}")
        with pytest.raises(ConfigError, match="cooldown_seconds"):
            load_config(write(tmp_path, text))
    ok = VALID.replace("cooldown_seconds: 30", "cooldown_seconds: 1")
    assert load_config(write(tmp_path, ok)).cooldown_seconds == 1


def test_missing_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = load_config(write(tmp_path, VALID))
    monkeypatch.delenv("CAM_PW", raising=False)
    assert config.missing_secrets() == ["CAM_PW"]
    monkeypatch.setenv("CAM_PW", "")
    assert config.missing_secrets() == ["CAM_PW"]  # empty counts as unset
    monkeypatch.setenv("CAM_PW", "x")
    assert config.missing_secrets() == []


def test_dry_run_only_needs_input_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    text = VALID.replace("dry_run: false", "dry_run: true") + "mqtt: {password_env: MQ_PW}\n"
    config = load_config(write(tmp_path, text))
    monkeypatch.delenv("CAM_PW", raising=False)
    monkeypatch.delenv("MQ_PW", raising=False)
    assert config.missing_secrets() == ["MQ_PW"]  # camera password not needed in dry-run


def test_bad_bind(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load_config(write(tmp_path, VALID + "http: {bind: nonsense}\n"))


def test_token_from_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config = load_config(write(tmp_path, VALID + "http: {token_env: SQ_TOKEN}\n"))
    monkeypatch.setenv("CAM_PW", "x")
    monkeypatch.delenv("SQ_TOKEN", raising=False)
    assert config.missing_secrets() == ["SQ_TOKEN"]
    with pytest.raises(ConfigError, match="SQ_TOKEN"):
        config.http.token()
    monkeypatch.setenv("SQ_TOKEN", "abc")
    assert config.http.token() == "abc"
    assert load_config(write(tmp_path, VALID)).http.token() is None


@pytest.mark.parametrize(
    ("bind", "token", "warns"),
    [
        ("127.0.0.1:8080", False, False),
        ("[::1]:8080", False, False),
        ("localhost:8080", False, False),
        ("0.0.0.0:8080", False, True),
        ("192.0.2.5:8080", False, True),
        ("0.0.0.0:8080", True, False),
    ],
)
def test_startup_warning_for_open_non_loopback_bind(
    tmp_path: Path, bind: str, token: bool, warns: bool
) -> None:
    extra = f"http:\n  bind: '{bind}'\n" + ("  token_env: SQ_TOKEN\n" if token else "")
    config = load_config(write(tmp_path, VALID + extra))
    assert bool(config.startup_warnings()) is warns


def test_main_logs_startup_warning(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    from frigate_squawk import __main__ as entry

    text = VALID + "http: {bind: '0.0.0.0:8080'}\n"
    monkeypatch.setenv("SQUAWK_CONFIG", str(write(tmp_path, text)))
    monkeypatch.setenv("CAM_PW", "x")

    def stop(coro: object) -> None:
        getattr(coro, "close", lambda: None)()

    monkeypatch.setattr(entry.asyncio, "run", stop)
    with caplog.at_level(logging.WARNING):
        entry.main()
    assert "non-loopback 0.0.0.0:8080 without http.token_env" in caplog.text
