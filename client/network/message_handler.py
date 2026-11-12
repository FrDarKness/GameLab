"""Decode WebSocket messages and publish them to the game thread."""

import json
import logging
from queue import Queue
from typing import Any

logger = logging.getLogger(__name__)


class MessageHandler:
    """Keep wire-format handling outside Panda3D's game loop."""

    def __init__(self, incoming_queue: Queue[dict[str, Any]]) -> None:
        self._incoming_queue = incoming_queue

    def handle_raw_message(self, raw_message: str | bytes) -> bool:
        try:
            if isinstance(raw_message, bytes):
                raw_message = raw_message.decode("utf-8")
            message = json.loads(raw_message)
            if not isinstance(message, dict):
                raise ValueError("JSON message must be an object")
        except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
            logger.warning("Discarding invalid server message: %s", exc)
            self.publish_event(
                "NETWORK_ERROR",
                code="INVALID_JSON",
                detail="Server sent an invalid JSON message",
            )
            return False

        self._incoming_queue.put(message)
        return True

    def publish_event(self, event_type: str, **payload: Any) -> None:
        self._incoming_queue.put({"type": event_type, **payload})
