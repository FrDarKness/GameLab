"""WebSocket client isolated from Panda3D's main thread."""

import asyncio
import json
import logging
from queue import Empty, Queue
from threading import Event, Lock, Thread
from typing import Any

import websockets

from client.network.message_handler import MessageHandler
from client.network.network_state import ConnectionStatus, NetworkState

logger = logging.getLogger(__name__)


class NetworkClient:
    """Run a WebSocket connection in its own thread and asyncio loop.

    The game thread communicates with the network thread only through
    ``queue.Queue`` instances. No Panda3D objects are accessed here.
    """

    def __init__(
        self,
        uri: str,
        *,
        incoming_queue: Queue[dict[str, Any]] | None = None,
        outgoing_queue: Queue[dict[str, Any]] | None = None,
        open_timeout: float = 5.0,
        close_timeout: float = 2.0,
    ) -> None:
        self.uri = uri
        self.incoming_queue = incoming_queue or Queue()
        self.outgoing_queue = outgoing_queue or Queue()
        self.state = NetworkState()
        self._message_handler = MessageHandler(self.incoming_queue)
        self._open_timeout = open_timeout
        self._close_timeout = close_timeout

        self._stop_requested = Event()
        self._lifecycle_lock = Lock()
        self._thread: Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._async_stop: asyncio.Event | None = None

    def connect(self) -> bool:
        """Start connecting in a background thread; return False if already running."""
        with self._lifecycle_lock:
            if self._thread is not None and self._thread.is_alive():
                return False

            self._stop_requested.clear()
            self.state.set_status(ConnectionStatus.CONNECTING)
            self._thread = Thread(
                target=self._thread_main,
                name="NetworkClientThread",
                daemon=False,
            )
            self._thread.start()
            return True

    def disconnect(self, timeout: float | None = 5.0) -> bool:
        """Request a clean shutdown and wait for the network thread.

        Returns True when the thread has stopped, or False if it exceeded
        ``timeout``. Calling this method from the network thread is unsupported.
        """
        with self._lifecycle_lock:
            thread = self._thread
            if thread is None or not thread.is_alive():
                self.state.set_status(ConnectionStatus.STOPPED)
                return True
            self._stop_requested.set()
            self.state.set_status(ConnectionStatus.STOPPING)
            loop = self._loop
            stop_event = self._async_stop

        if loop is not None and stop_event is not None:
            loop.call_soon_threadsafe(stop_event.set)

        thread.join(timeout)
        return not thread.is_alive()

    def send_message(self, message: dict[str, Any]) -> bool:
        """Queue a JSON object for sending; return False while disconnected."""
        if not isinstance(message, dict):
            raise TypeError("message must be a dictionary")
        json.dumps(message)  # Fail in the caller's thread for non-JSON values.
        if self.state.status is not ConnectionStatus.CONNECTED:
            return False
        if self._stop_requested.is_set():
            return False
        self.outgoing_queue.put(message)
        return True

    def get_message(self, timeout: float | None = None) -> dict[str, Any]:
        """Wait for the next server message or network event."""
        return self.incoming_queue.get(timeout=timeout)

    def drain_messages(self, max_messages: int | None = None) -> list[dict[str, Any]]:
        """Return all currently queued messages, up to the optional limit."""
        messages: list[dict[str, Any]] = []
        while max_messages is None or len(messages) < max_messages:
            try:
                messages.append(self.incoming_queue.get_nowait())
            except Empty:
                break
        return messages

    def _thread_main(self) -> None:
        try:
            asyncio.run(self._run())
        except Exception as exc:
            logger.exception("Network client thread failed")
            self.state.set_status(ConnectionStatus.DISCONNECTED, str(exc))
            self._message_handler.publish_event(
                "NETWORK_ERROR", code="CONNECTION_FAILED", detail=str(exc)
            )
        finally:
            with self._lifecycle_lock:
                self._loop = None
                self._async_stop = None
            if self._stop_requested.is_set():
                self.state.set_status(ConnectionStatus.STOPPED)

    async def _run(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._async_stop = asyncio.Event()
        if self._stop_requested.is_set():
            self._async_stop.set()
            return
        # ``websockets.connect`` returns an awaitable ``Connect`` object,
        # not a coroutine, so create_task() rejects it on websockets 12+.
        # ensure_future() accepts both coroutines and general awaitables.
        connect_task = asyncio.ensure_future(
            websockets.connect(
                self.uri,
                open_timeout=self._open_timeout,
                close_timeout=self._close_timeout,
            )
        )
        stop_task = asyncio.create_task(self._async_stop.wait())

        done, _ = await asyncio.wait(
            {connect_task, stop_task}, return_when=asyncio.FIRST_COMPLETED
        )
        if stop_task in done:
            connect_task.cancel()
            await asyncio.gather(connect_task, return_exceptions=True)
            return

        stop_task.cancel()
        await asyncio.gather(stop_task, return_exceptions=True)

        try:
            websocket = connect_task.result()
            async with websocket:
                self.state.set_status(ConnectionStatus.CONNECTED)
                self._message_handler.publish_event("NETWORK_CONNECTED")
                await self._run_connection(websocket)
        except Exception as exc:
            if self._stop_requested.is_set():
                return
            logger.warning("WebSocket connection lost: %s", exc)
            self.state.set_status(ConnectionStatus.DISCONNECTED, str(exc))
            self._message_handler.publish_event(
                "NETWORK_DISCONNECTED", detail=str(exc)
            )

    async def _run_connection(self, websocket: Any) -> None:
        receiver_task = asyncio.create_task(self._receive_messages(websocket))
        sender_task = asyncio.create_task(self._send_messages(websocket))
        stop_task = asyncio.create_task(self._async_stop.wait())
        tasks = {receiver_task, sender_task, stop_task}

        done, pending = await asyncio.wait(
            tasks, return_when=asyncio.FIRST_COMPLETED
        )
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)

        if stop_task not in done:
            for task in done:
                exception = task.exception()
                if exception is not None:
                    raise exception
            raise ConnectionError("WebSocket connection closed")

    async def _receive_messages(self, websocket: Any) -> None:
        async for raw_message in websocket:
            self._message_handler.handle_raw_message(raw_message)

    async def _send_messages(self, websocket: Any) -> None:
        while not self._async_stop.is_set():
            try:
                message = self.outgoing_queue.get_nowait()
            except Empty:
                await asyncio.sleep(0.02)
                continue
            await websocket.send(json.dumps(message, separators=(",", ":")))
