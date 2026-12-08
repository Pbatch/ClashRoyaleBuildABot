"""Checks that the browser UI stays in sync with the Python API and config."""

import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from typing import get_args

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from clashroyalebuildabot.api import EventHub, create_app
from clashroyalebuildabot.bot.controller import BotController, BotStatus
from clashroyalebuildabot.config import BotConfig, Config, LogLevel
from clashroyalebuildabot.constants.paths import WEB_DIR
from clashroyalebuildabot.constants.screenshot import (
    SCREENSHOT_HEIGHT,
    SCREENSHOT_WIDTH,
)
from clashroyalebuildabot.game.cards import DECK_SIZE
from clashroyalebuildabot.game.screens import ScreenName
from tests.conftest import default_config

WEB_ROOT = Path(WEB_DIR)
HTML_TEXT = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
CSS_TEXT = (WEB_ROOT / "style.css").read_text(encoding="utf-8")
JS_TEXT = (WEB_ROOT / "app.js").read_text(encoding="utf-8")


class _PageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.data_keys: list[str] = []
        self.select_options: dict[str, list[str]] = {}
        self.assets: list[str] = []
        self._current_select: str | None = None
        self._current_option_value: str | None = None
        self._in_option = False

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        attr_map = dict(attrs)
        if tag == "link" and attr_map.get("rel") == "stylesheet":
            href = attr_map.get("href")
            if href:
                self.assets.append(href)
        elif tag == "script":
            src = attr_map.get("src")
            if src:
                self.assets.append(src)
        key = attr_map.get("data-key")
        if key:
            self.data_keys.append(key)
            if tag == "select":
                self._current_select = key
                self.select_options[key] = []
        elif tag == "option" and self._current_select is not None:
            self._in_option = True
            self._current_option_value = attr_map.get("value")

    def handle_data(self, data: str) -> None:
        if self._in_option and self._current_option_value is None:
            self._current_option_value = data.strip()

    def handle_endtag(self, tag: str) -> None:
        if tag == "option" and self._in_option:
            assert self._current_select is not None
            assert self._current_option_value is not None
            self.select_options[self._current_select].append(
                self._current_option_value
            )
            self._in_option = False
            self._current_option_value = None
        elif tag == "select":
            self._current_select = None


def _parse_page() -> _PageParser:
    parser = _PageParser()
    parser.feed(HTML_TEXT)
    return parser


def _config_keys() -> set[str]:
    keys: set[str] = set()
    for section, values in default_config().model_dump().items():
        for name in values:
            keys.add(f"{section}.{name}")
    return keys


@pytest.fixture
def app() -> FastAPI:
    controller = BotController(default_config(), [])
    return create_app(controller, EventHub())


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1")


def test_web_ui_assets_are_served(client: TestClient) -> None:
    page = _parse_page()
    assert "/style.css" in page.assets
    assert "/app.js" in page.assets
    expected_types = {
        "/style.css": "text/css",
        "/app.js": "application/javascript",
    }
    for asset in page.assets:
        response = client.get(asset)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith(
            expected_types[asset]
        )


def test_settings_form_matches_config_schema() -> None:
    page = _parse_page()
    assert set(page.data_keys) == _config_keys()
    assert len(page.data_keys) == len(set(page.data_keys))


def test_select_options_match_config_literals() -> None:
    page = _parse_page()
    assert page.select_options["bot.log_level"] == list(get_args(LogLevel))
    policy_values = list(get_args(BotConfig.model_fields["policy"].annotation))
    assert page.select_options["bot.policy"] == policy_values


def test_js_api_and_websocket_routes_exist(
    app: FastAPI, client: TestClient
) -> None:
    openapi_paths = app.openapi()["paths"]
    http_routes = {
        (method.upper(), path)
        for path, methods in openapi_paths.items()
        for method in methods
    }

    for method, path in re.findall(
        r'\bapi\(\s*"(GET|POST|PATCH)"\s*,\s*"(/[^"]+)"', JS_TEXT
    ):
        assert (method, f"/api{path}") in http_routes

    for action in re.findall(r'\bcontrol\(\s*"([^"]+)"\s*\)', JS_TEXT):
        assert ("POST", f"/api/{action}") in http_routes

    ws_paths = re.findall(r'\bstream\(\s*"(/[^"]+)"', JS_TEXT)
    assert ws_paths
    with client:
        for path in ws_paths:
            with client.websocket_connect(f"ws://127.0.0.1:8000/api{path}"):
                pass


def test_js_constants_match_python() -> None:
    match = re.search(r"const\s+DECK_SIZE\s*=\s*(\d+)\s*;", JS_TEXT)
    assert match is not None
    assert int(match.group(1)) == DECK_SIZE

    status_block = re.search(
        r"const\s+STATUS_TEXT\s*=\s*\{([^}]+)\}", JS_TEXT, re.DOTALL
    )
    assert status_block is not None
    status_keys = set(re.findall(r"(\w+)\s*:", status_block.group(1)))
    assert {s.value for s in BotStatus} <= status_keys

    screens_block = re.search(
        r"const\s+SCREENS\s*=\s*\{([^}]+)\}", JS_TEXT, re.DOTALL
    )
    assert screens_block is not None
    screen_keys = set(re.findall(r"(\w+)\s*:", screens_block.group(1)))
    assert screen_keys <= {s.value for s in ScreenName}


def test_css_screenshot_aspect_ratio_matches_constants() -> None:
    expected = f"aspect-ratio: {SCREENSHOT_WIDTH} / {SCREENSHOT_HEIGHT};"
    assert expected in CSS_TEXT


def test_app_js_has_valid_syntax() -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node not installed")
    result = subprocess.run(
        [node, "--check", str(WEB_ROOT / "app.js")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr


def test_config_sections_cover_all_fields() -> None:
    assert set(Config.model_fields) == {"bot", "adb", "visuals", "ingame"}


def test_html_has_no_inline_event_handlers() -> None:
    assert not re.search(r"\son[a-z]+\s*=", HTML_TEXT, re.IGNORECASE)
