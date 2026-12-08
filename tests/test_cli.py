"""Tests for the clashroyalebuildabot CLI entry point."""

import subprocess
from typing import Never

import pytest
from loguru import logger

from clashroyalebuildabot import cli
from clashroyalebuildabot.utils.error_handling import WikifiedError
from tests.conftest import default_config


def test_parse_args_defaults_and_flags() -> None:
    defaults = cli.parse_args([])
    assert defaults.command is None
    assert defaults.host == "127.0.0.1"
    assert defaults.port == 8000
    assert defaults.headless is False

    custom = cli.parse_args(
        ["--headless", "--host", "0.0.0.0", "--port", "9000"]
    )
    assert custom.headless is True
    assert custom.host == "0.0.0.0"
    assert custom.port == 9000

    assert cli.parse_args(["install"]).command == "install"
    assert cli.parse_args(["adb"]).command == "adb"


def test_warn_if_exposed_only_warns_off_loopback() -> None:
    warnings: list[str] = []
    sink = logger.add(
        lambda m: warnings.append(m.record["message"]), level="WARNING"
    )
    try:
        cli._warn_if_exposed("127.0.0.1")
        cli._warn_if_exposed("localhost")
        assert warnings == []

        cli._warn_if_exposed("0.0.0.0")
        assert len(warnings) == 1
        assert "no authentication" in warnings[0]
    finally:
        logger.remove(sink)


def test_main_dispatches_adb_passthrough(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[list[str]] = []

    def fake_adb(args: list[str]) -> int:
        seen.append(list(args))
        return 42

    monkeypatch.setattr(cli, "run_adb", fake_adb)
    with pytest.raises(SystemExit) as exited:
        cli.main(["adb", "-s", "emu", "devices"])
    assert exited.value.code == 42
    assert seen == [["-s", "emu", "devices"]]


def test_run_adb_installs_if_outdated_and_returns_exit_code(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    installed = False
    commands: list[list[str]] = []

    def fake_install() -> None:
        nonlocal installed
        installed = True

    def fake_run(
        cmd: list[str], *, check: bool = False
    ) -> subprocess.CompletedProcess[bytes]:
        commands.append(cmd)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(cli, "adb_up_to_date", lambda: False)
    monkeypatch.setattr(cli, "install_adb", fake_install)
    monkeypatch.setattr(cli.subprocess, "run", fake_run)

    assert cli.run_adb(["devices"]) == 0
    assert installed is True
    assert commands == [[cli.ADB_PATH, "devices"]]


def test_main_dispatches_install(monkeypatch: pytest.MonkeyPatch) -> None:
    called = False

    def fake_install_all() -> None:
        nonlocal called
        called = True

    monkeypatch.setattr(cli, "install_all", fake_install_all)
    cli.main(["install"])
    assert called is True


def test_main_runs_server_and_propagates_wikified_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[tuple[str, int, bool]] = []
    monkeypatch.setattr(cli, "load_config", default_config)

    def fake_run(
        config: object,
        host: str,
        port: int,
        open_browser: bool,
        actions: object = None,
        policy: object = None,
    ) -> None:
        calls.append((host, port, open_browser))

    monkeypatch.setattr(cli, "run", fake_run)
    cli.main(["--headless", "--host", "127.0.0.1", "--port", "8123"])
    assert calls == [("127.0.0.1", 8123, False)]

    def broken(*_args: object, **_kwargs: object) -> Never:
        raise WikifiedError("005", "bad config")

    monkeypatch.setattr(cli, "run", broken)
    with pytest.raises(WikifiedError, match="E005"):
        cli.main(["--headless"])
