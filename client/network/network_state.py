"""Thread-safe connection state shared with the game thread."""

from enum import Enum
from threading import Lock


class ConnectionStatus(str, Enum):
    DISCONNECTED = "DISCONNECTED"
    CONNECTING = "CONNECTING"
    CONNECTED = "CONNECTED"
    STOPPING = "STOPPING"
    STOPPED = "STOPPED"


class NetworkState:
    """A small thread-safe holder for network connection status."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._status = ConnectionStatus.DISCONNECTED
        self._error: str | None = None

    @property
    def status(self) -> ConnectionStatus:
        with self._lock:
            return self._status

    @property
    def error(self) -> str | None:
        with self._lock:
            return self._error

    def set_status(
        self, status: ConnectionStatus, error: str | None = None
    ) -> None:
        with self._lock:
            self._status = status
            self._error = error
