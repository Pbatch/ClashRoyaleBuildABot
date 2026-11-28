import shutil
from pathlib import Path

import pytest
import yaml

from clashroyalebuildabot.config import Config, load_config, save_config
from clashroyalebuildabot.constants.paths import DEFAULT_CONFIG_PATH
from clashroyalebuildabot.utils.error_handling import WikifiedError


@pytest.fixture
def defaults_path(tmp_path: Path) -> Path:
    path = tmp_path / "default_config.yaml"
    shutil.copy(DEFAULT_CONFIG_PATH, path)
    return path


@pytest.fixture
def user_path(tmp_path: Path) -> Path:
    return tmp_path / "config.yaml"


@pytest.fixture
def defaults(defaults_path: Path, user_path: Path) -> Config:
    return load_config(user_path, defaults_path)


def write(path: Path, text: str) -> None:
    path.write_text(text, encoding="utf-8")


def test_shipped_defaults_load(defaults: Config) -> None:
    assert isinstance(defaults, Config)
    assert defaults.ingame.play_action == 1


def test_user_config_overrides_and_keeps_other_defaults(
    defaults: Config, defaults_path: Path, user_path: Path
) -> None:
    write(user_path, "bot:\n  log_level: ERROR\n")

    config = load_config(user_path, defaults_path)

    assert config.bot.log_level == "ERROR"
    assert config.bot.load_deck == defaults.bot.load_deck
    assert config.ingame == defaults.ingame


def test_empty_user_config_means_defaults(
    defaults: Config, defaults_path: Path, user_path: Path
) -> None:
    write(user_path, "# nothing changed\n")
    assert load_config(user_path, defaults_path) == defaults


def test_log_level_is_case_insensitive(
    defaults_path: Path, user_path: Path
) -> None:
    write(user_path, "bot:\n  log_level: warning\n")
    assert load_config(user_path, defaults_path).bot.log_level == "WARNING"


def test_numeric_device_serial_is_read_as_text(
    defaults_path: Path, user_path: Path
) -> None:
    write(user_path, "adb:\n  device_serial: 12345\n")
    assert load_config(user_path, defaults_path).adb.device_serial == "12345"


def test_non_mapping_user_config_raises_e002(
    defaults_path: Path, user_path: Path
) -> None:
    write(user_path, "- not\n- a mapping\n")
    with pytest.raises(WikifiedError, match="E002"):
        load_config(user_path, defaults_path)


@pytest.mark.parametrize(
    ("text", "setting"),
    [
        ("ingame:\n  play_actoin: 1.5\n", "ingame.play_actoin"),
        ("ingame:\n  play_action: fast\n", "ingame.play_action"),
        ("ingame:\n  play_action: 0\n", "ingame.play_action"),
        ("bot:\n  log_level: LOUD\n", "bot.log_level"),
        ("bot:\n  deck: [knight, archers]\n", "bot.deck"),
        (
            (
                "bot:\n  deck: [knight, knight, archers, cannon, witch, "
                "musketeer, minipekka, baby_dragon]\n"
            ),
            "bot.deck",
        ),
        (
            (
                "bot:\n  deck: [not_a_card, archers, cannon, witch, "
                "musketeer, minipekka, baby_dragon, knight]\n"
            ),
            "bot.deck",
        ),
        ("visual:\n  show_images: true\n", "visual"),
    ],
)
def test_invalid_setting_raises_e002_naming_it(
    defaults_path: Path, user_path: Path, text: str, setting: str
) -> None:
    write(user_path, text)
    with pytest.raises(WikifiedError, match="E002") as e:
        load_config(user_path, defaults_path)
    assert setting in str(e.value)


def test_gui_assignment_is_validated(defaults: Config) -> None:
    with pytest.raises(ValueError, match="greater than 0"):
        defaults.ingame.play_action = -1


def test_save_writes_only_changed_settings(
    defaults: Config, defaults_path: Path, user_path: Path
) -> None:
    defaults.ingame.play_action = 1.5

    save_config(defaults, user_path, defaults_path)

    saved = yaml.safe_load(user_path.read_text(encoding="utf-8"))
    assert saved == {"ingame": {"play_action": 1.5}}


def test_save_then_load_round_trips(
    defaults: Config, defaults_path: Path, user_path: Path
) -> None:
    defaults.bot.load_deck = not defaults.bot.load_deck

    save_config(defaults, user_path, defaults_path)

    assert load_config(user_path, defaults_path) == defaults


def test_saving_defaults_writes_no_settings(
    defaults: Config, defaults_path: Path, user_path: Path
) -> None:
    save_config(defaults, user_path, defaults_path)
    assert yaml.safe_load(user_path.read_text(encoding="utf-8")) is None


def test_save_failure_raises_e009(
    defaults: Config, defaults_path: Path, tmp_path: Path
) -> None:
    # A file where the folder should be.
    (tmp_path / "taken").write_text("", encoding="utf-8")
    with pytest.raises(WikifiedError, match="E009"):
        save_config(
            defaults, tmp_path / "taken" / "config.yaml", defaults_path
        )


def test_save_creates_the_folder(
    defaults: Config, defaults_path: Path, tmp_path: Path
) -> None:
    # Installed, the data folder doesn't exist until the bot first writes.
    path = tmp_path / "missing" / "config.yaml"
    save_config(defaults, path, defaults_path)
    assert path.is_file()


def test_save_never_touches_the_defaults(
    defaults: Config, defaults_path: Path, user_path: Path
) -> None:
    before = defaults_path.read_text(encoding="utf-8")
    defaults.bot.log_level = "ERROR"
    save_config(defaults, user_path, defaults_path)
    assert defaults_path.read_text(encoding="utf-8") == before


def test_deck_names_are_normalized_and_round_trip(
    defaults_path: Path, user_path: Path
) -> None:
    deck = [
        "Hog_Rider",
        "Musketeer",
        "Ice_Spirit",
        "Skeletons",
        "Cannon",
        "Fireball",
        "The_Log",
        "Ice_Golem",
    ]
    write(user_path, f"bot:\n  deck: {deck!r}\n")

    config = load_config(user_path, defaults_path)

    assert config.bot.deck == [name.lower() for name in deck]
    save_config(config, user_path, defaults_path)
    assert load_config(user_path, defaults_path).bot.deck == config.bot.deck
