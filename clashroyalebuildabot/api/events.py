"""Hands events from the bot's threads to WebSocket clients on the server's
event loop."""

import asyncio
import contextlib
import threading
from collections.abc import Generator
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from loguru import Message


class Channel:
    """Fans items out to subscribers, each with its own bounded queue.

    ``publish`` may be called from any thread. A subscriber that falls
    behind loses its oldest items rather than slowing the bot down.
    """

    def __init__(self, queue_size: int) -> None:
        self.queue_size = queue_size
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._queues: set[asyncio.Queue[Any]] = set()

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        """Deliver to subscribers on loop, the server's event loop."""
        with self._lock:
            self._loop = loop

    def detach(self) -> None:
        with self._lock:
            self._loop = None

    @property
    def has_subscribers(self) -> bool:
        with self._lock:
            return bool(self._queues)

    @contextlib.contextmanager
    def subscribe(self) -> Generator[asyncio.Queue[Any]]:
        """A queue receiving every item published while the block runs.
        Must be entered on the attached loop."""
        queue: asyncio.Queue[Any] = asyncio.Queue(maxsize=self.queue_size)
        with self._lock:
            self._queues.add(queue)
        try:
            yield queue
        finally:
            with self._lock:
                self._queues.discard(queue)

    def publish(self, item: object) -> None:
        with self._lock:
            loop = self._loop
            has_subscribers = bool(self._queues)
        if loop is None or not has_subscribers:
            return
        # The loop closes on shutdown, possibly while the bot still runs.
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(self._deliver, item)

    def _deliver(self, item: object) -> None:
        """Runs on the loop, so the queues aren't touched across threads."""
        with self._lock:
            queues = list(self._queues)
        for queue in queues:
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(item)


class EventHub:
    """The API's streams: JSON events (status changes and log lines),
    annotated frames as JPEG bytes, and each frame's state as JSON."""

    def __init__(self) -> None:
        self.events = Channel(queue_size=1000)
        # Only the newest frame matters to a viewer, and the newest state to
        # a client playing the game.
        self.frames = Channel(queue_size=1)
        self.states = Channel(queue_size=1)

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        for channel in (self.events, self.frames, self.states):
            channel.attach(loop)

    def detach(self) -> None:
        for channel in (self.events, self.frames, self.states):
            channel.detach()

    def log_sink(self, message: "Message") -> None:
        """A loguru sink. Mustn't log itself, or it would loop."""
        record = message.record
        self.events.publish(
            {
                "type": "log",
                "time": record["time"].isoformat(),
                "level": record["level"].name,
                "source": (
                    f"{record['module']}:{record['function']}:{record['line']}"
                ),
                "message": record["message"],
            }
        )
