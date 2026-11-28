"""Where the bot's files are."""

import os
import sys

# The package folder, and the project folder above it.
SRC_DIR = os.path.dirname(os.path.dirname(__file__))
APP_DIR = os.path.dirname(SRC_DIR)

# Shipped with the bot, inside the package, and only read.
DEFAULT_CONFIG_PATH = os.path.join(SRC_DIR, "default_config.yaml")
# Unit, card and elixir numbers from the game's files, made by
# ClashRoyaleBuildABotResearch's game_data/export_game_data.py.
GAME_DATA_PATH = os.path.join(SRC_DIR, "data", "game_data.json")
# The browser UI the API serves at / (index.html, style.css, app.js).
WEB_DIR = os.path.join(SRC_DIR, "web")
WEB_UI_PATH = os.path.join(WEB_DIR, "index.html")
# The screen server the bot runs on the device: a dex jar built from
# jpeg_server/JpegServer.java, run with app_process. See jpeg_screen.py.
JPEG_SERVER_PATH = os.path.join(SRC_DIR, "data", "jpeg-server.jar")

# Shipped in git, in the project folder: only the web UI uses it, so it stays
# out of the installed package.
LOGO_PATH = os.path.join(APP_DIR, "media", "logo.png")


def _data_dir() -> str:
    """Where the bot writes its files: the project folder when it runs from
    a clone, so they sit next to the code, and a per-user folder when it's
    installed (``uv tool install``), where the folder above the package is
    the environment's site-packages."""
    if os.path.isfile(os.path.join(APP_DIR, "pyproject.toml")):
        return APP_DIR
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser(
            os.path.join("~", "AppData", "Local")
        )
        return os.path.join(base, "ClashRoyaleBuildABot")
    base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser(
        os.path.join("~", ".local", "share")
    )
    return os.path.join(base, "clashroyalebuildabot")


# Written at runtime, outside the package, so they survive updates.
DATA_DIR = _data_dir()
USER_CONFIG_PATH = os.path.join(DATA_DIR, "config.yaml")
DEBUG_DIR = os.path.join(DATA_DIR, "debug")
SCREENSHOTS_DIR = os.path.join(DEBUG_DIR, "screenshots")
LABELS_DIR = os.path.join(DEBUG_DIR, "labels")
# Downloaded by setup (see clashroyalebuildabot/install.py).
ADB_DIR = os.path.join(DATA_DIR, "platform-tools")
ADB_PATH = os.path.join(
    ADB_DIR, "adb.exe" if sys.platform == "win32" else "adb"
)
MODELS_DIR = os.path.join(DATA_DIR, "models")
