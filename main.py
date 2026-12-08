"""Starts the bot from a clone: run ``uv run python main.py``. To change your
deck without writing code, edit ``bot.deck`` in ``config.yaml`` or the web UI.
To use custom Action classes or a Policy, set ``ACTIONS`` or ``POLICY`` below;
see docs/bot-development.md.

It takes the same options as the ``clashroyalebuildabot`` command, such as
``--headless``, ``install`` and ``adb``."""

from clashroyalebuildabot.utils.error_handling import WikifiedError

try:
    from clashroyalebuildabot.actions.generic.action import Action
    from clashroyalebuildabot.bot.policy import Policy
    from clashroyalebuildabot.cli import main
except ImportError as e:
    raise WikifiedError("001", "Missing imports.") from e


# Your own Policy here replaces the actions' scoring; see "Writing a
# policy" in docs/bot-development.md. None: bot.policy in the config decides.
POLICY: Policy | None = None

# Your own deck as 8 Action classes; None uses bot.deck from config.yaml
# (default_config.yaml by default).
ACTIONS: list[type[Action]] | None = None


if __name__ == "__main__":
    main(actions=ACTIONS, policy=POLICY)
