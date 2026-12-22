import math
import random
from pathlib import Path
from typing import Any
from direct.gui.DirectGui import DGG, DirectButton, DirectFrame, DirectLabel, DirectSlider
from panda3d.core import ClockObject, Filename, LineSegs, NodePath, TextNode


def _make_circle_outline(
    parent: NodePath,
    radius: float,
    color: tuple[float, float, float, float],
    thickness: float = 1.6,
    segments: int = 36,
) -> NodePath:

    segs = LineSegs()
    segs.setThickness(thickness)
    segs.setColor(*color)
    for i in range(segments + 1):
        angle = (2.0 * math.pi * i) / segments
        x = radius * math.cos(angle)
        z = radius * math.sin(angle)
        if i == 0:
            segs.moveTo(x, 0.0, z)
        else:
            segs.drawTo(x, 0.0, z)
    return parent.attachNewNode(segs.create())


class MusicPlayer:
    SUPPORTED_EXTS = {".mp3", ".wav", ".ogg", ".flac", ".m4a"}

    BG_COLOR = (0.145, 0.153, 0.173, 0.94)
    ACCENT_COLOR = (0.83, 0.67, 0.42, 1.0)
    TEXT_MAIN = (0.93, 0.94, 0.96, 1.0)
    TEXT_DIM = (0.68, 0.70, 0.74, 1.0)

    COLLAPSED_FRAME = (-0.38, 0.38, 0.008, 0.085)
    EXPANDED_FRAME = (-0.38, 0.38, -0.095, 0.085)

    def __init__(self, game: Any, music_dir: str | Path | None = None) -> None:
        self.game = game
        self.clock = ClockObject.getGlobalClock()
        base_dir = Path(__file__).resolve().parent
        self.music_dir = Path(music_dir) if music_dir else base_dir / "music"
        self.music_dir.mkdir(parents=True, exist_ok=True)

        self.tracks: list[Path] = self._scan_tracks()
        self.current_index = 0
        self.current_sound = None
        self.is_paused = False
        self.paused_time = 0.0
        self.play_started_at = 0.0
        self.volume = 0.55
        self._is_expanded = False

        self.root = DirectFrame(
            parent=game.aspect2d,
            frameColor=self.BG_COLOR,
            frameSize=self.COLLAPSED_FRAME,
            pos=(-0.95, 0, 0.88),
        )

        self.time_label = DirectLabel(
            parent=self.root,
            text="0:00 / 0:00",
            text_scale=0.022,
            text_fg=self.TEXT_DIM,
            text_align=TextNode.ALeft,
            frameColor=(0, 0, 0, 0),
            pos=(-0.34, 0, 0.052),
        )

        self.track_label = DirectLabel(
            parent=self.root,
            text="НЕТ ТРЕКОВ В /music",
            text_scale=0.023,
            text_fg=self.TEXT_MAIN,
            text_align=TextNode.ARight,
            frameColor=(0, 0, 0, 0),
            pos=(0.34, 0, 0.052),
        )

        self.progress_bg = DirectFrame(
            parent=self.root,
            frameColor=(0.32, 0.34, 0.38, 0.9),
            frameSize=(-0.34, 0.34, -0.0025, 0.0025),
            pos=(0.0, 0, 0.024),
        )
        self.progress_fill = DirectFrame(
            parent=self.root,
            frameColor=self.ACCENT_COLOR,
            frameSize=(0.0, 0.001, -0.003, 0.003),
            pos=(-0.34, 0, 0.024),
        )

        self.controls_node = self.root.attachNewNode("music_controls")

        self.prev_btn, self.prev_ring = self._create_circle_button(
            x=-0.295, z=-0.038, label="|<", command=self.prev_track
        )
        self.play_btn, self.play_ring = self._create_circle_button(
            x=-0.195, z=-0.038, label=">", command=self.toggle_play, active=True
        )
        self.stop_btn, self.stop_ring = self._create_circle_button(
            x=-0.095, z=-0.038, label="[]", command=self.stop_track
        )
        self.next_btn, self.next_ring = self._create_circle_button(
            x=0.005, z=-0.038, label=">|", command=self.next_track
        )

        self.vol_label = DirectLabel(
            parent=self.controls_node,
            text="VOL 55%",
            text_scale=0.019,
            text_fg=self.TEXT_DIM,
            text_align=TextNode.ACenter,
            frameColor=(0, 0, 0, 0),
            pos=(0.205, 0, -0.014),
        )

        self.vol_slider = DirectSlider(
            parent=self.controls_node,
            range=(0.0, 1.0),
            value=self.volume,
            pageSize=0.1,
            frameSize=(-0.135, 0.135, -0.004, 0.004),
            frameColor=(0.85, 0.87, 0.90, 0.85),
            thumb_frameSize=(-0.011, 0.011, -0.014, 0.014),
            thumb_frameColor=self.ACCENT_COLOR,
            thumb_relief=DGG.FLAT,
            relief=DGG.FLAT,
            pos=(0.205, 0, -0.045),
            command=self._on_volume_change,
        )

        self.controls_node.hide()

        self._task_name = f"music_player_tick_{id(self)}"
        self.game.taskMgr.add(self._tick_task, self._task_name)

        if self.tracks:
            self.shuffle_and_start()

    def _tick_task(self, task: Any) -> int:
        self.update()
        return task.cont

    def _update_hover_state(self) -> None:
        mw = getattr(self.game, "mouseWatcherNode", None)
        if mw is None or not mw.hasMouse():
            self._set_expanded(False)
            return

        mouse_pos = mw.getMouse()
        aspect = self.game.getAspectRatio()
        cursor_x = mouse_pos.getX() * aspect
        cursor_z = mouse_pos.getY()

        root_pos = self.root.getPos(self.game.aspect2d)
        rel_x = cursor_x - root_pos.getX()
        rel_z = cursor_z - root_pos.getZ()

        left, right, bottom, top = (
            self.EXPANDED_FRAME if self._is_expanded else self.COLLAPSED_FRAME
        )
        hovered = (left <= rel_x <= right) and (bottom <= rel_z <= top)
        self._set_expanded(hovered)

    def _set_expanded(self, expanded: bool) -> None:
        if self._is_expanded == expanded:
            return
        self._is_expanded = expanded
        if expanded:
            self.root["frameSize"] = self.EXPANDED_FRAME
            self.controls_node.show()
        else:
            self.controls_node.hide()
            self.root["frameSize"] = self.COLLAPSED_FRAME

    def _create_circle_button(
        self,
        x: float,
        z: float,
        label: str,
        command: Any,
        active: bool = False,
    ) -> tuple[DirectButton, NodePath]:
        radius = 0.034
        color = self.ACCENT_COLOR if active else self.TEXT_MAIN
        btn = DirectButton(
            parent=self.controls_node,
            text=label,
            text_scale=0.023,
            text_fg=color,
            text_pos=(0.0, -0.007),
            frameColor=(0, 0, 0, 0),
            frameSize=(-radius, radius, -radius, radius),
            relief=DGG.FLAT,
            pos=(x, 0, z),
            command=command,
        )
        ring = _make_circle_outline(btn, radius=radius, color=color, thickness=1.5)
        return btn, ring

    def _set_play_visual(self, playing: bool) -> None:
        self.play_ring.removeNode()
        color = self.ACCENT_COLOR if playing else self.TEXT_MAIN
        self.play_btn["text"] = "||" if playing else ">"
        self.play_btn["text_fg"] = color
        self.play_ring = _make_circle_outline(self.play_btn, radius=0.034, color=color, thickness=1.5)

    def _on_volume_change(self) -> None:
        self.volume = float(self.vol_slider["value"])
        self.vol_label["text"] = f"VOL {int(round(self.volume * 100))}%"
        if self.current_sound is not None:
            self.current_sound.setVolume(self.volume)

    def _scan_tracks(self) -> list[Path]:
        if not self.music_dir.is_dir():
            return []
        return sorted(
            p for p in self.music_dir.iterdir()
            if p.is_file() and p.suffix.lower() in self.SUPPORTED_EXTS
        )

    @staticmethod
    def _format_title(path: Path, max_len: int = 24) -> str:
        name = path.stem
        return name if len(name) <= max_len else name[: max_len - 3] + "..."

    @staticmethod
    def _fmt_time(seconds: float) -> str:
        total = max(0, int(seconds))
        return f"{total // 60}:{total % 60:02d}"

    def _get_elapsed(self) -> float:
        if self.current_sound is None:
            return 0.0
        if self.is_paused:
            return self.paused_time
        elapsed = self.paused_time + (self.clock.getRealTime() - self.play_started_at)
        snd_time = self.current_sound.getTime()
        if snd_time > 0.1:
            elapsed = snd_time
        return max(0.0, elapsed)

    def _load_track(self, index: int, auto_play: bool = True) -> None:
        if not self.tracks:
            self.track_label["text"] = "ПАПКА /music ПУСТА"
            self.time_label["text"] = "0:00 / 0:00"
            return

        if self.current_sound is not None:
            self.current_sound.stop()
            self.current_sound = None

        self.current_index = index % len(self.tracks)
        track_path = self.tracks[self.current_index]
        vfs_path = Filename.from_os_specific(str(track_path)).getFullpath()

        self.current_sound = self.game.loader.loadMusic(vfs_path)
        self.track_label["text"] = self._format_title(track_path)
        self.paused_time = 0.0
        self.progress_fill["frameSize"] = (0.0, 0.001, -0.003, 0.003)

        if self.current_sound is not None:
            self.current_sound.setVolume(self.volume)
            length = self.current_sound.length()
            self.time_label["text"] = f"0:00 / {self._fmt_time(length)}"
            if auto_play:
                self.current_sound.play()
                self.play_started_at = self.clock.getRealTime()
                self.is_paused = False
                self._set_play_visual(True)
            else:
                self.is_paused = True
                self._set_play_visual(False)

    def shuffle_and_start(self) -> None:
        self.tracks = self._scan_tracks()
        if not self.tracks:
            self.track_label["text"] = "ПАПКА /music ПУСТА"
            self.time_label["text"] = "0:00 / 0:00"
            return

        if len(self.tracks) > 1:
            previous_track = (
                self.tracks[self.current_index]
                if 0 <= self.current_index < len(self.tracks)
                else None
            )
            random.shuffle(self.tracks)
            if previous_track is not None and self.tracks[0] == previous_track:
                self.tracks.append(self.tracks.pop(0))

        self._load_track(0, auto_play=True)

    def toggle_play(self) -> None:
        if not self.tracks:
            self.tracks = self._scan_tracks()
            if self.tracks:
                self._load_track(0, auto_play=True)
            return

        if self.current_sound is None:
            self._load_track(self.current_index, auto_play=True)
            return

        if self.is_paused:
            self.current_sound.setTime(self.paused_time)
            self.current_sound.setVolume(self.volume)
            self.current_sound.play()
            self.play_started_at = self.clock.getRealTime()
            self.is_paused = False
            self._set_play_visual(True)
        else:
            self.paused_time = self._get_elapsed()
            self.current_sound.stop()
            self.is_paused = True
            self._set_play_visual(False)

    def stop_track(self) -> None:
        if self.current_sound is not None:
            self.current_sound.stop()
            self.paused_time = 0.0
            self.is_paused = True
            self._set_play_visual(False)
            self.progress_fill["frameSize"] = (0.0, 0.001, -0.003, 0.003)
            length = self.current_sound.length()
            self.time_label["text"] = f"0:00 / {self._fmt_time(length)}"

    def next_track(self) -> None:
        if self.tracks:
            self._load_track(self.current_index + 1, auto_play=True)

    def prev_track(self) -> None:
        if self.tracks:
            self._load_track(self.current_index - 1, auto_play=True)

    def update(self) -> None:
        self._update_hover_state()

        if not self.tracks or self.current_sound is None or self.is_paused:
            return

        status = self.current_sound.status()
        if status != self.current_sound.PLAYING:
            self.next_track()
            return

        cur = self._get_elapsed()
        total = self.current_sound.length()
        if total > 0.0:
            cur = min(cur, total)
            self.time_label["text"] = f"{self._fmt_time(cur)} / {self._fmt_time(total)}"
            ratio = max(0.0, min(1.0, cur / total))
            self.progress_fill["frameSize"] = (0.0, 0.68 * ratio, -0.003, 0.003)
        else:
            self.time_label["text"] = f"{self._fmt_time(cur)} / --:--"

    def set_pos(self, x: float, z: float) -> None:
        self.root.setPos(x, 0, z)

    def destroy(self) -> None:
        self.game.taskMgr.remove(self._task_name)
        if self.current_sound is not None:
            self.current_sound.stop()
        self.root.destroy()
