import os
from pathlib import Path

import pytest

import clashroyalebuildabot.constants.paths as constants

# Files the bot writes at runtime. They must live outside the package, so
# updates don't touch them.
WRITTEN_AT_RUNTIME = [
    "USER_CONFIG_PATH",
    "DEBUG_DIR",
    "SCREENSHOTS_DIR",
    "LABELS_DIR",
    "ADB_DIR",
    "ADB_PATH",
    "MODELS_DIR",
]
# Files that ship with the bot and are only read.
SHIPPED = ["DEFAULT_CONFIG_PATH", "GAME_DATA_PATH", "JPEG_SERVER_PATH"]


def _inside(path: str, directory: str) -> bool:
    path, directory = os.path.abspath(path), os.path.abspath(directory)
    return os.path.commonpath([path, directory]) == directory


@pytest.mark.parametrize("name", WRITTEN_AT_RUNTIME)
def test_runtime_files_are_outside_the_package(name: str) -> None:
    path = getattr(constants, name)
    assert not _inside(path, constants.SRC_DIR)
    assert _inside(path, constants.DATA_DIR)


def test_a_clone_writes_to_the_project_folder() -> None:
    assert constants.DATA_DIR == constants.APP_DIR


def test_an_install_writes_to_the_user_data_folder(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Installed, the folder above the package is site-packages, with no
    # pyproject.toml.
    monkeypatch.setattr(constants, "APP_DIR", str(tmp_path / "site-packages"))
    monkeypatch.setattr(constants.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "share"))
    assert constants._data_dir() == str(
        tmp_path / "share" / "clashroyalebuildabot"
    )
    monkeypatch.setattr(constants.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "Local"))
    assert constants._data_dir() == str(
        tmp_path / "Local" / "ClashRoyaleBuildABot"
    )


@pytest.mark.parametrize("name", SHIPPED)
def test_shipped_files_are_inside_the_package(name: str) -> None:
    assert _inside(getattr(constants, name), constants.SRC_DIR)


def test_logo_is_in_the_project_folder() -> None:
    assert os.path.isfile(constants.LOGO_PATH)
    assert not _inside(constants.LOGO_PATH, constants.SRC_DIR)
