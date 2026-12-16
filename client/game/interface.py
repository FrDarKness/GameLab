import os
import re
import math
import logging
from queue import Empty, Queue
from typing import Any

from direct.gui.DirectGui import DirectButton, DirectEntry, DirectFrame, DirectLabel

from client.network import ConnectionStatus, NetworkClient

logger = logging.getLogger(__name__)


# noinspection PyArgumentList
class Interface:
    """Build game menus and convert user actions into game-thread events."""

    _ROOM_DIGITS = frozenset("0123456789")

    def __init__(self, game: Any) -> None:
        self.game = game
        self.network: NetworkClient | None = None
        self.room_id: str | None = None
        self.player_id: str | None = None
        self.room_ready = False
        self.race_started = False
        self.race_ready_sent = False
        self.race_over = False
        self._action_pending: str | None = None
        self._first_message: dict[str, str] = {}
        self._game_events: Queue[dict[str, Any]] = Queue()
        self._pending_room_keys: list[str] = []
        self._pending_room_snapshot: tuple[str, int] | None = None
        self._last_room_text = ""
        self._last_room_cursor = 0
        self._closed = False
        self._endpoint = os.getenv("GAMELAB_WS_URL", "ws://127.0.0.1:8000/ws/rooms")
        # Obtain this bearer token from POST /api/auth/login before joining a room.
        self._access_token = os.getenv("GAMELAB_ACCESS_TOKEN")

        self.frame = DirectFrame(
            parent=game.aspect2d,
            frameColor=(0.025, 0.045, 0.075, 0.94),
            frameSize=(-0.82, 0.82, -0.72, 0.72),
        )
        self.title = self._label("MULTIPLAYER", 0.48, scale=0.09)
        self.status = self._label("Choose an option", 0.23, scale=0.047)
        self.room_label = self._label("", 0.05, scale=0.06)

        self.single_button = self._button("SINGLE PLAYER", -0.28, self.start_single_player)
        self.multiplayer_button = self._button("MULTIPLAYER", -0.48, self.show_multiplayer)
        self.create_button = self._button("CREATE ROOM", -0.12, self.create_room)
        self.create_button.setPos(-0.38, 0, 0.0)
        self.create_button.setScale(0.75)
        self.room_entry = DirectEntry(
            parent=self.frame,
            initialText="",
            scale=0.07,
            width=5,
            numLines=1,
            focus=0,
            frameColor=(0.12, 0.16, 0.22, 1),
            text_fg=(1, 1, 1, 1),
            cursorKeys=1,
            focusInCommand=self._on_room_entry_focus,
            focusOutCommand=self._on_room_entry_blur,
            pos=(-0.38, 0, -0.18),
        )
        self.room_entry.guiItem.setMaxChars(5)
        self.room_entry.accept(
            self.room_entry.guiItem.getTypeEvent(), self._on_room_entry_type
        )
        self.join_button = self._button("JOIN ROOM", -0.43, self.join_room)
        self.join_button.setPos(-0.38, 0, -0.38)
        self.join_button.setScale(0.75)
        self.leave_button = self._button("LEAVE ROOM", -0.43, self.leave_room)
        self.back_button = self._button("BACK", -0.60, self.show_main_menu)
        self.back_button.setPos(-0.38, 0, -0.60)
        self.back_button.setScale(0.75)
        self.keypad_buttons: list[DirectButton] = []
        keypad_layout = (
            ("1", 0.10, 0.0), ("2", 0.38, 0.0), ("3", 0.66, 0.0),
            ("4", 0.10, -0.15), ("5", 0.38, -0.15), ("6", 0.66, -0.15),
            ("7", 0.10, -0.30), ("8", 0.38, -0.30), ("9", 0.66, -0.30),
            ("DEL", 0.10, -0.45), ("0", 0.38, -0.45), ("CLR", 0.66, -0.45),
        )
        for label, x, y in keypad_layout:
            if label == "DEL":
                command, extra_args = self.delete_room_digit, []
            elif label == "CLR":
                command, extra_args = self.clear_room_digits, []
            else:
                command, extra_args = self.append_room_digit, [label]
            key_button = DirectButton(
                parent=self.frame,
                text=label,
                text_scale=0.05,
                text_fg=(1, 1, 1, 1),
                frameColor=(0.10, 0.38, 0.62, 1),
                frameSize=(-0.11, 0.11, -0.055, 0.055),
                command=command,
                extraArgs=extra_args,
                pos=(x, 0, y),
            )
            key_button.hide()
            self.keypad_buttons.append(key_button)
        self.race_status = DirectLabel(
            parent=game.aspect2d,
            text="READY",
            text_fg=(0.5, 1.0, 0.65, 1),
            text_scale=0.045,
            frameColor=(0.025, 0.045, 0.075, 0.85),
            pos=(-0.92, 0, 0.9),
        )
        self.race_leave_button = DirectButton(
            parent=game.aspect2d,
            text="LEAVE ROOM",
            text_scale=0.042,
            text_fg=(1, 1, 1, 1),
            frameColor=(0.48, 0.12, 0.12, 0.95),
            frameSize=(-0.48, 0.48, -0.07, 0.07),
            command=self.leave_room,
            pos=(0.82, 0, 0.9),
        )
        # Players explicitly ready up before the server starts its countdown.
        self.race_ready_button = DirectButton(
            parent=game.aspect2d,
            text="READY TO RACE",
            text_scale=0.038,
            text_fg=(1, 1, 1, 1),
            frameColor=(0.12, 0.42, 0.2, 0.95),
            frameSize=(-0.42, 0.42, -0.07, 0.07),
            command=self.send_ready,
            pos=(0.0, 0, 0.9),
        )
        self.race_status.hide()
        self.race_leave_button.hide()
        self.race_ready_button.hide()

        self.engine_button = DirectButton(
            parent=game.aspect2d,
            text="ENGINE: OFF [L]",
            text_scale=0.032,
            text_fg=(1, 1, 1, 1),
            frameColor=(0.55, 0.16, 0.16, 0.95),
            frameSize=(-0.18, 0.18, -0.045, 0.045),
            command=self.game.toggle_car_engine,
            pos=(0.95, 0, -0.73),
        )
        self.engine_button.hide()

        self.speedometer = DirectLabel(
            parent=game.aspect2d,
            text="0 km/h",
            text_fg=(0.92, 0.96, 1.0, 1.0),
            text_scale=0.075,
            frameColor=(0.025, 0.045, 0.075, 0.85),
            frameSize=(-0.32, 0.32, -0.06, 0.08),
            pos=(0.95, 0, -0.85),
        )
        self.speedometer.hide()

        self._show_main_menu()

    def _label(self, text: str, y: float, *, scale: float) -> DirectLabel:
        return DirectLabel(
            parent=self.frame,
            text=text,
            text_fg=(0.92, 0.96, 1, 1),
            text_align=0,
            text_scale=scale,
            frameColor=(0, 0, 0, 0),
            pos=(0, 0, y),
        )

    def _button(self, text: str, y: float, command: Any) -> DirectButton:
        return DirectButton(
            parent=self.frame,
            text=text,
            text_scale=0.052,
            text_fg=(1, 1, 1, 1),
            frameColor=(0.10, 0.38, 0.62, 1),
            frameSize=(-0.48, 0.48, -0.075, 0.075),
            command=command,
            pos=(0, 0, y),
        )

    def update_engine(self, is_on: bool) -> None:
        """Reflect the current local or authoritative engine state in the HUD."""
        if is_on:
            self.engine_button["text"] = "ENGINE: ON [L]"
            self.engine_button["frameColor"] = (0.14, 0.52, 0.24, 0.95)
        else:
            self.engine_button["text"] = "ENGINE: OFF [L]"
            self.engine_button["frameColor"] = (0.55, 0.16, 0.16, 0.95)

    def update_speedometer(self, speed: float, gear: int = 1, clutch: bool = False) -> None:
        """Update the dial and gear display from the latest car snapshot."""
        kmh = int(abs(speed) * 1.5)
        if gear == -1:
            gear_text = "R"
        elif gear == 0:
            gear_text = "N"
        else:
            gear_text = str(gear)

        clutch_tag = " [C]" if clutch else ""
        self.speedometer["text"] = f"[{gear_text}]{clutch_tag}  {kmh} km/h"

    def _set_visible(self, widget: Any, visible: bool) -> None:
        widget.show() if visible else widget.hide()

    def _show_main_menu(self) -> None:
        self.title["text"] = "GAMELAB"
        self.status["text"] = "Select a game mode"
        self.room_label["text"] = ""
        self.room_entry["focus"] = 0
        self._remember_room_entry()
        self.race_status.hide()
        self.engine_button.hide()
        self.speedometer.hide()
        self.race_leave_button.hide()
        for widget in (self.single_button, self.multiplayer_button):
            self._set_visible(widget, True)
        for widget in (self.create_button, self.room_entry, self.join_button, self.leave_button, self.back_button):
            self._set_visible(widget, False)
        self._set_keypad_visible(False)

    def show_main_menu(self) -> None:
        self._show_main_menu()

    def show_multiplayer(self) -> None:
        """Show room creation and joining controls without starting a socket yet."""
        self.title["text"] = "MULTIPLAYER"
        self.status["text"] = "Create or join a room"
        self.room_label["text"] = ""
        for widget in (self.single_button, self.multiplayer_button):
            self._set_visible(widget, False)
        for widget in (self.create_button, self.room_entry, self.join_button, self.back_button):
            self._set_visible(widget, True)
        self._set_visible(self.leave_button, False)
        self._set_keypad_visible(True)
        self.room_entry["focus"] = 1
        self._remember_room_entry()
        if self._input_diagnostics_enabled():
            print(
                "[input-debug] Multiplayer opened; DirectEntry focus:",
                self.room_entry.guiItem.getFocus(),
            )

    def start_single_player(self) -> None:
        """Enter local gameplay while leaving room and server-race state inactive."""
        self.room_ready = False
        self.race_started = False
        self.race_ready_sent = False
        self.race_over = False
        self.game.gameplay_active = True
        self.game.render.show()
        self.frame.hide()
        self.speedometer.show()
        self.engine_button.show()

    def _enter_race_view(self) -> None:
        self.game.gameplay_active = True
        self.game.render.show()
        self.frame.hide()
        self.race_status["text"] = f"READY 0/2  |  ROOM {self.room_id or ''}"
        self.race_status.show()
        self.race_leave_button.show()
        self.race_ready_button.show()
        self.speedometer.show()
        self.engine_button.show()

    def _return_to_room_lobby(self, status: str) -> None:
        self.game.gameplay_active = False
        self.game.render.hide()
        self.race_status.hide()
        self.race_leave_button.hide()
        self.race_ready_button.hide()
        self.engine_button.hide()
        self.speedometer.hide()
        self.frame.show()
        self.title["text"] = "ROOM LOBBY"
        self.status["text"] = status
        self._set_visible(self.leave_button, True)

    def _publish_game_event(self, event_type: str, **payload: Any) -> None:
        self._game_events.put({"type": event_type, **payload})

    def drain_game_events(self) -> list[dict[str, Any]]:
        """Return pending events for the scene loop, which owns Panda3D nodes."""
        events: list[dict[str, Any]] = []
        while True:
            try:
                events.append(self._game_events.get_nowait())
            except Empty:
                return events

    def send_car_controls(self, controls: dict[str, Any]) -> bool:
        """Send input intent only; the server computes multiplayer coordinates."""
        # Send input only; the server computes and returns authoritative coordinates.
        if not self.room_ready or self.network is None:
            return False
        return self.network.send_message({"action": "CAR_CONTROLS", "controls": controls})

    def send_ready(self) -> None:
        """Mark this player ready so the server can start its shared countdown."""
        if self.race_ready_sent or self.network is None or not self.room_ready:
            return
        if self.network.send_message({"action": "READY"}):
            self.race_ready_sent = True
            self.race_ready_button["text"] = "READY ✓"
            self.race_ready_button["frameColor"] = (0.14, 0.52, 0.24, 0.95)

    def create_room(self) -> None:
        """Request a new room; connection and first send continue asynchronously."""
        self._connect_for_room({"action": "CREATE"}, "Creating room…")

    def join_room(self) -> None:
        """Validate the five-digit room code before opening a WebSocket connection."""
        room_id = self.room_entry.get().strip()
        if not re.fullmatch(r"[0-9]{5}", room_id):
            self.status["text"] = "Room number must contain exactly five digits"
            return
        self._connect_for_room({"action": "JOIN", "room_id": room_id}, "Connecting to room…")

    def _set_keypad_visible(self, visible: bool) -> None:
        for button in self.keypad_buttons:
            self._set_visible(button, visible)

    def append_room_digit(self, digit: str) -> None:
        if digit not in self._ROOM_DIGITS:
            return
        current = "".join(
            character for character in self.room_entry.get()
            if character in self._ROOM_DIGITS
        )[:5]
        if len(current) >= 5:
            return
        cursor = min(self.room_entry.getCursorPosition(), len(current))
        updated = current[:cursor] + digit + current[cursor:]
        self.room_entry.enterText(updated)
        self.room_entry.setCursorPosition(cursor + 1)
        self._remember_room_entry()

    def delete_room_digit(self) -> None:
        current = "".join(
            character for character in self.room_entry.get()
            if character in self._ROOM_DIGITS
        )[:5]
        cursor = min(self.room_entry.getCursorPosition(), len(current))
        if cursor == 0:
            return
        self.room_entry.enterText(current[:cursor - 1] + current[cursor:])
        self.room_entry.setCursorPosition(cursor - 1)
        self._remember_room_entry()

    def clear_room_digits(self) -> None:
        self.room_entry.enterText("")
        self._remember_room_entry()

    @staticmethod
    def _input_diagnostics_enabled() -> bool:
        return os.getenv("GAMELAB_INPUT_DIAGNOSTICS") == "1"

    def _on_room_entry_focus(self) -> None:
        if self._input_diagnostics_enabled():
            print(
                "[input-debug] DirectEntry focus-in; actual focus:",
                self.room_entry.guiItem.getFocus(),
            )

    def _on_room_entry_blur(self) -> None:
        if self._input_diagnostics_enabled():
            print("[input-debug] DirectEntry focus-out")

    def _on_room_entry_type(self, *_event_args: Any) -> None:
        entered = self.room_entry.get()
        filtered = "".join(character for character in entered if "0" <= character <= "9")[:5]
        if filtered != entered:
            self.room_entry.enterText(filtered)
        if self._input_diagnostics_enabled():
            print(
                f"[input-debug] DirectEntry type event; focus="
                f"{self.room_entry.guiItem.getFocus()}, text={self.room_entry.get()!r}"
            )

    @staticmethod
    def _validated_car_state(raw_state: Any) -> dict[str, float] | None:
        """Reject non-finite or out-of-range snapshots before game-loop delivery."""
        fields = ("x", "y", "z", "heading", "speed")
        if not isinstance(raw_state, dict):
            return None
        state: dict[str, float] = {}
        for field in fields:
            value = raw_state.get(field)
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return None
            try:
                numeric_value = float(value)
            except (OverflowError, ValueError):
                return None
            if not math.isfinite(numeric_value) or abs(numeric_value) > 1_000_000:
                return None
            state[field] = numeric_value
        return state

    def queue_raw_room_key(self, button: str) -> None:
        """Defer native key input so DirectEntry is edited on the UI thread."""
        if not self.room_entry.guiItem.getFocus():
            return
        if button not in self._ROOM_DIGITS and button not in {"backspace", "delete"}:
            return

        if self._pending_room_snapshot is None:
            self._pending_room_snapshot = (
                self._last_room_text, self._last_room_cursor
            )
        self._pending_room_keys.append(button)

    def _flush_raw_room_keys(self) -> None:
        if not self._pending_room_keys:
            return

        pending = self._pending_room_keys
        snapshot = self._pending_room_snapshot
        self._pending_room_keys = []
        self._pending_room_snapshot = None
        if snapshot is None or not self.room_entry.guiItem.getFocus():
            return

        original_text, original_cursor = snapshot
        current_text = self.room_entry.get()
        if current_text != original_text:
            if self._input_diagnostics_enabled():
                print("[input-debug] Native DirectEntry input handled this frame")
            return

        text = original_text
        cursor = min(original_cursor, len(text))
        for button in pending:
            if button in self._ROOM_DIGITS:
                if len(text) < 5:
                    text = text[:cursor] + button + text[cursor:]
                    cursor += 1
            elif button == "backspace" and cursor > 0:
                text = text[:cursor - 1] + text[cursor:]
                cursor -= 1
            elif button == "delete" and cursor < len(text):
                text = text[:cursor] + text[cursor + 1:]

        if text != original_text:
            self.room_entry.enterText(text)
            self.room_entry.setCursorPosition(cursor)
        if self._input_diagnostics_enabled():
            print(f"[input-debug] Raw-key fallback applied; text={text!r}")

    def _remember_room_entry(self) -> None:
        self._last_room_text = self.room_entry.get()
        self._last_room_cursor = self.room_entry.getCursorPosition()

    def _connect_for_room(self, request: dict[str, str], status: str) -> None:
        """Start the socket worker and let later queued events complete room setup."""
        if not self._access_token:
            self.status["text"] = "Log in through /api/auth/login and set GAMELAB_ACCESS_TOKEN"
            return
        if self.network is not None:
            if self.network.state.status not in (ConnectionStatus.STOPPED, ConnectionStatus.DISCONNECTED):
                self.status["text"] = "A room connection is already active"
                return
            self.network.disconnect(timeout=0)
        self.network = NetworkClient(self._endpoint, auth_token=self._access_token)
        self._action_pending = request["action"]
        self._first_message = request
        self.room_id = request.get("room_id")
        self.player_id = None
        self.room_ready = False
        self.race_started = False
        self.race_ready_sent = False
        self.race_over = False
        self.status["text"] = status
        self._show_lobby()
        self.network.connect()

    def _show_lobby(self) -> None:
        self.game.gameplay_active = False
        self.game.render.hide()
        self.engine_button.hide()
        self.speedometer.hide()
        self.frame.show()
        self.title["text"] = "ROOM LOBBY"
        self._set_visible(self.single_button, False)
        self._set_visible(self.multiplayer_button, False)
        for widget in (self.create_button, self.room_entry, self.join_button, self.back_button):
            self._set_visible(widget, False)
        self.room_entry["focus"] = 0
        self._set_keypad_visible(False)
        self.race_status.hide()
        self.race_leave_button.hide()
        self._set_visible(self.leave_button, True)

    def leave_room(self) -> None:
        """Leave the server room and clear local race UI and opponent state."""
        self._publish_game_event("ROOM_LEFT")
        self.room_ready = False
        self.race_started = False
        self.race_ready_sent = False
        self.race_over = False
        if self.network is not None:
            self.network.disconnect(timeout=0)
            self.network = None
        self._action_pending = None
        self.room_id = None
        self.player_id = None
        self.race_status.hide()
        self.race_leave_button.hide()
        self.race_ready_button.hide()
        self.frame.show()
        self._show_main_menu()
        self.game.gameplay_active = False
        self.game.render.hide()
        self.engine_button.hide()
        self.speedometer.hide()

    def update(self) -> None:
        """Refresh widgets from queued events without waiting for network operations."""
        self._flush_raw_room_keys()
        self._remember_room_entry()
        if self.network is None:
            return
        for message in self.network.drain_messages():
            event_type = message.get("type")
            if event_type == "NETWORK_CONNECTED":
                if self._action_pending is not None:
                    if self.network.send_message(self._first_message):
                        self._action_pending = None
                    else:
                        self.status["text"] = "Could not send room request"
            elif event_type == "ROOM_CREATED":
                room_id = message.get("room_id")
                player_id = message.get("player_id")
                if not isinstance(room_id, str) or not isinstance(player_id, str):
                    logger.warning("Ignoring malformed ROOM_CREATED message: %r", message)
                    continue
                self.room_id = room_id
                self.player_id = player_id
                self._set_room_waiting()
            elif event_type == "ROOM_JOINED":
                room_id = message.get("room_id")
                player_id = message.get("player_id")
                other_player_ids = message.get("other_player_ids", [])
                if (
                    not isinstance(room_id, str)
                    or not isinstance(player_id, str)
                    or not isinstance(other_player_ids, list)
                    or any(
                    not isinstance(other_id, str) for other_id in other_player_ids
                    )
                ):
                    logger.warning("Ignoring malformed ROOM_JOINED message: %r", message)
                    continue
                self.room_id = room_id
                self.player_id = player_id
                self.room_ready = message.get("state") == "READY"
                if self.room_ready:
                    self.race_started = False
                    self.race_ready_sent = False
                    self.race_over = False
                    self.race_ready_button["text"] = "READY TO RACE"
                    self.race_ready_button["frameColor"] = (0.12, 0.42, 0.2, 0.95)
                    for other_id in other_player_ids:
                        self._publish_game_event("PLAYER_JOINED", player_id=other_id)
                    self._enter_race_view()
            elif event_type == "PLAYER_JOINED":
                joined_player_id = message.get("player_id")
                if not isinstance(joined_player_id, str) or joined_player_id == self.player_id:
                    continue
                self.room_id = str(message.get("room_id", self.room_id or ""))
                self.room_ready = message.get("state") == "READY"
                self.race_started = False
                self.race_ready_sent = False
                self.race_over = False
                self.race_ready_button["text"] = "READY TO RACE"
                self.race_ready_button["frameColor"] = (0.12, 0.42, 0.2, 0.95)
                self.status["text"] = "READY — second player connected"
                self.room_label["text"] = f"ROOM {self.room_id}"
                if self.room_ready:
                    self._publish_game_event("PLAYER_JOINED", player_id=joined_player_id)
                    self._enter_race_view()
            elif event_type == "PLAYER_LEFT":
                left_player_id = message.get("player_id")
                if isinstance(left_player_id, str) and left_player_id != self.player_id:
                    self._publish_game_event("PLAYER_LEFT", player_id=left_player_id)
                self.room_ready = False
                if not self.race_over:
                    self._return_to_room_lobby("Waiting for second player…")
            elif event_type == "CAR_STATE":
                player_id = message.get("player_id")
                state = self._validated_car_state(message.get("state"))
                if not isinstance(player_id, str) or state is None:
                    logger.warning("Ignoring malformed CAR_STATE message: %r", message)
                    continue
                self._publish_game_event(
                    "CAR_STATE", player_id=player_id, state=state
                )
            elif event_type == "PLAYER_READY":
                if message.get("player_id") == self.player_id:
                    self.race_ready_sent = True
                self.race_status["text"] = (
                    f"READY {message.get('ready_count', 0)}/2  |  ROOM {self.room_id or ''}"
                )
            elif event_type == "COUNTDOWN":
                self.race_status["text"] = f"STARTING IN {message.get('seconds', '?')}"
            elif event_type == "RACE_STARTED":
                self.race_started = True
                self.race_status["text"] = "GO!  |  LAP 0/3"
                self.race_ready_button.hide()
            elif event_type in {"CHECKPOINT", "LAP_STARTED", "LAP_COMPLETED"}:
                player_id = message.get("player_id")
                lap = message.get("lap", 0)
                if player_id == self.player_id:
                    if event_type == "CHECKPOINT":
                        self.race_status["text"] = f"{message.get('checkpoint')}  |  LAP {lap}/3"
                    else:
                        self.race_status["text"] = f"LAP {lap}/3  |  {message.get('next_checkpoint', '')}"
            elif event_type in {"RACE_FINISHED", "RACE_ABORTED"}:
                winner_id = message.get("winner_id")
                if event_type == "RACE_ABORTED":
                    self.race_started = False
                    self.room_ready = False
                    self.race_over = False
                    self._return_to_room_lobby("Race cancelled: player disconnected")
                    continue
                elif message.get("reason") == "opponent_disconnected" and winner_id == self.player_id:
                    result_text = "YOU WIN — OPPONENT DISCONNECTED"
                elif winner_id == self.player_id:
                    result_text = "YOU WIN!  |  3 LAPS COMPLETE"
                elif isinstance(winner_id, str):
                    result_text = "YOU LOSE  |  OPPONENT FINISHED"
                else:
                    result_text = "RACE FINISHED"
                self.race_started = False
                self.room_ready = False
                self.race_over = True
                self.race_status["text"] = result_text
                self.race_ready_button.hide()
            elif event_type == "ERROR":
                self.status["text"] = str(message.get("detail", "Room request failed"))
                self._action_pending = None
            elif event_type in ("NETWORK_ERROR", "NETWORK_DISCONNECTED"):
                detail = message.get("detail") or message.get("code") or "Connection lost"
                self.status["text"] = f"Connection error: {detail}"
                self._action_pending = None
                if self.room_id is not None:
                    self.room_ready = False
                    self._publish_game_event("ROOM_CONNECTION_LOST")
                    self._return_to_room_lobby(self.status["text"])

        if self.network.state.status is ConnectionStatus.CONNECTING and self._action_pending:
            self.status["text"] = "Connecting to server…"

    def _set_room_waiting(self) -> None:
        self.status["text"] = "Waiting for second player…"
        self.room_label["text"] = f"ROOM {self.room_id}"

    def destroy(self) -> None:
        """Stop networking and destroy DirectGUI elements during app shutdown."""
        if self._closed:
            return
        self._closed = True
        if self.network is not None:
            self.network.disconnect(timeout=0)
        self.frame.destroy()
