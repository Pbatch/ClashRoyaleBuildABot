"""The ``clashroyalebuildabot`` command: starts the bot with its web UI and
API, or with ``install`` or ``adb``, sets up or runs the bot's copy of ADB.
"""

from clashroyalebuildabot.utils.error_handling import WikifiedError

try:
    import argparse
    import contextlib
    import subprocess
    import sys
    import threading
    import time
    import webbrowser
    from collections.abc import Sequence

    import uvicorn
    from loguru import logger

    from clashroyalebuildabot.actions.generic.action import Action
    from clashroyalebuildabot.api import EventHub, create_app
    from clashroyalebuildabot.api.security import is_loopback
    from clashroyalebuildabot.bot.controller import BotController
    from clashroyalebuildabot.bot.policy import Policy
    from clashroyalebuildabot.config import Config, load_config
    from clashroyalebuildabot.constants.paths import ADB_PATH, DATA_DIR
    from clashroyalebuildabot.install import (
        adb_up_to_date,
        install_adb,
        install_all,
    )
    from clashroyalebuildabot.utils.logger import follow_log_level
except ImportError as e:
    raise WikifiedError("001", "Missing imports.") from e


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Clash Royale Build-A-Bot")
    parser.add_argument(
        "--headless",
        action="store_true",
        help="don't open the web UI in a browser",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="address for the API (default: %(default)s)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        help="port for the API (default: %(default)s)",
    )
    commands = parser.add_subparsers(dest="command", metavar="command")
    commands.add_parser(
        "install",
        help="download the bot's copy of ADB and the models, then exit",
    )
    commands.add_parser(
        "adb",
        help="run the bot's copy of ADB, e.g. `adb devices`",
        add_help=False,
    )
    return parser.parse_args(argv)


def _warn_if_exposed(host: str) -> None:
    if not is_loopback(host):
        logger.warning(
            f"The API has no authentication, and {host} may be reachable "
            "from other machines: anyone who can reach it can control the "
            "device."
        )


def _api_server(
    controller: BotController, hub: EventHub, host: str, port: int
) -> uvicorn.Server:
    _warn_if_exposed(host)
    app = create_app(controller, hub, host=host)
    logger.info(
        f"Web UI at http://{host}:{port}/, API at http://{host}:{port}/api "
        f"(docs at /docs), MCP at http://{host}:{port}/mcp"
    )
    return uvicorn.Server(
        uvicorn.Config(app, host=host, port=port, log_level="warning")
    )


def _open_when_started(server: uvicorn.Server, url: str) -> None:
    """Open url in a browser once server is accepting connections."""

    def wait_then_open() -> None:
        while not server.started:
            if server.should_exit:
                return
            time.sleep(0.05)
        logger.info(f"Opening the web UI at {url}")
        webbrowser.open(url)

    threading.Thread(target=wait_then_open, daemon=True).start()


def run(
    config: Config,
    host: str,
    port: int,
    open_browser: bool,
    actions: Sequence[type[Action]] | None = None,
    policy: Policy | None = None,
) -> None:
    logger.info(f"Settings, debug output, ADB and models are in {DATA_DIR}")
    hub = EventHub()
    controller = BotController(
        config, list(actions) if actions is not None else None, policy
    )
    follow_log_level(controller, [hub.log_sink])
    server = _api_server(controller, hub, host, port)
    if open_browser:
        # A browser can't reach 0.0.0.0 or ::, so open those on loopback.
        browse_host = "127.0.0.1" if host in ("0.0.0.0", "::") else host
        if ":" in browse_host:
            browse_host = f"[{browse_host}]"
        _open_when_started(server, f"http://{browse_host}:{port}/")
    # Ctrl+C makes uvicorn shut down, which stops the bot cleanly. uvicorn
    # then raises the KeyboardInterrupt again, which needs no traceback.
    with contextlib.suppress(KeyboardInterrupt):
        server.run()


def run_adb(args: Sequence[str]) -> int:
    """Run the bot's own copy of ADB, installing it first if needed, and
    return its exit code."""
    if not adb_up_to_date():
        install_adb()
    return subprocess.run([ADB_PATH, *args], check=False).returncode


def main(
    argv: Sequence[str] | None = None,
    actions: Sequence[type[Action]] | None = None,
    policy: Policy | None = None,
) -> None:
    """The ``clashroyalebuildabot`` command. main.py calls it with your own
    actions and policy."""
    argv = list(sys.argv[1:] if argv is None else argv)
    # Everything after "adb" goes to ADB as it is, flags included, which
    # argparse can't pass through.
    if argv[:1] == ["adb"]:
        sys.exit(run_adb(argv[1:]))
    args = parse_args(argv)
    if args.command == "install":
        install_all()
        return
    try:
        config = load_config()
        run(
            config,
            args.host,
            args.port,
            open_browser=not args.headless,
            actions=actions,
            policy=policy,
        )
    except WikifiedError:
        raise
    except Exception as e:
        logger.error(f"An error occurred in main loop: {e}")
        sys.exit(1)
