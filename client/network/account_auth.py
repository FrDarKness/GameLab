"""Non-blocking account login and registration requests for the game client."""

from __future__ import annotations

import json
from queue import Queue
from threading import Event, Thread
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class AccountAuthClient:
    """Send account requests on a worker and publish plain results to the UI queue."""

    def __init__(self, api_base: str, results: Queue[dict[str, Any]]) -> None:
        self.api_base = api_base.rstrip("/")
        self.results = results
        self._busy = Event()

    def submit(self, login: str, password: str, *, register: bool = False) -> bool:
        """Start login (or register then login) without blocking Panda3D's frame."""
        if self._busy.is_set():
            return False
        self._busy.set()
        Thread(
            target=self._run,
            args=(login, password, register),
            name="AccountAuthThread",
            daemon=True,
        ).start()
        return True

    def _run(self, login: str, password: str, register: bool) -> None:
        try:
            credentials = {"login": login, "password": password}
            if register:
                self._post("/api/auth/register", credentials)
            token = self._post("/api/auth/login", credentials)
            access_token = token.get("access_token")
            if not isinstance(access_token, str) or not access_token:
                raise ValueError("Сервер не вернул access token")
            self.results.put({
                "type": "AUTH_SUCCESS",
                "access_token": access_token,
                "login": login,
            })
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            self.results.put({"type": "AUTH_ERROR", "detail": str(exc)})
        finally:
            self._busy.clear()

    def _post(self, path: str, payload: dict[str, str]) -> dict[str, Any]:
        data = json.dumps(payload).encode("utf-8")
        request = Request(
            f"{self.api_base}{path}",
            data=data,
            headers={"Content-Type": "application/json", "Accept": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=10) as response:
                result = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            try:
                body = json.loads(exc.read().decode("utf-8"))
                detail = body.get("detail", f"HTTP {exc.code}")
            except (UnicodeDecodeError, json.JSONDecodeError):
                detail = f"HTTP {exc.code}"
            raise ValueError(str(detail)) from exc
        except URLError as exc:
            raise OSError(f"Не удалось связаться с сервером: {exc.reason}") from exc
        if not isinstance(result, dict):
            raise ValueError("Сервер вернул некорректный ответ")
        return result
