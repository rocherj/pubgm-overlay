"""Screen + sound recording, delegated to QtScrcpy's own recorder.

QtScrcpy records from inside the running session: it starts a ``Recorder`` as soon
as a session is created with a non-empty ``RecordPath`` (see ``Device`` in the C++
core). So "start recording" here means: write the record options into QtScrcpy's
``userdata.ini`` and start/reconnect a session; "stop" clears the path and ends the
session so the file is finalized with a valid container.

No capture is re-implemented in Python: the video/audio pipeline stays QtScrcpy's.
"""

from __future__ import annotations

import datetime as _dt
from pathlib import Path
from typing import List, Optional, Tuple

from .config import RecordingSettings, config_dir
from .qtscrcpy import QtScrcpyInstall, UserDataIni

FORMATS = ("mp4", "mkv")


class Recorder:
    """Drives QtScrcpy's built-in recorder through its user data file."""

    def __init__(self, install: QtScrcpyInstall, settings: RecordingSettings) -> None:
        self.install = install
        self.settings = settings
        self._active = False
        self._current_file: Optional[Path] = None
        self._folder: Optional[Path] = None
        self._stamp = ""

    # -- helpers ------------------------------------------------------------ #
    @property
    def folder(self) -> Path:
        if self.settings.folder:
            path = Path(self.settings.folder).expanduser()
        else:
            path = config_dir() / "recordings"
        path.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def format_extension(self) -> str:
        index = self.settings.format_index
        return FORMATS[index] if 0 <= index < len(FORMATS) else FORMATS[0]

    @property
    def active(self) -> bool:
        return self._active

    @property
    def current_file(self) -> Optional[Path]:
        return self._current_file

    def _session_folder(self, stamp: str) -> Path:
        """Folder handed to QtScrcpy: one per session, timestamped."""
        folder = self.folder
        if self.settings.session_folders:
            folder = folder / stamp
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _write_settings(self, path: str) -> None:
        ini = UserDataIni(self.install.userdata_ini)
        ini.set("RecordPath", path)
        ini.set("RecordFormatIndex", int(self.settings.format_index))
        ini.set("RecordScreen", bool(self.settings.record_screen))
        ini.set("RecordBackGround", bool(self.settings.background))
        ini.save()

    def _serial(self) -> str:
        return self.install.serial or "device"

    # -- public ------------------------------------------------------------- #
    def prepare_session(self) -> Tuple[Path, str]:
        """Write the record options for a session that is about to start."""
        if not self.install.userdata_ini.parent.exists():
            raise FileNotFoundError(f"QtScrcpy user data not found: {self.install.userdata_ini}")
        stamp = _dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        folder = self._session_folder(stamp)
        self._write_settings(str(folder))
        self._folder = folder
        self._stamp = stamp
        return folder, stamp

    def disable(self) -> None:
        """Make sure the next session does not record by itself."""
        if self.install.userdata_ini.parent.exists():
            self._write_settings("")
        self._active = False

    def start(self) -> Tuple[bool, str]:
        if self._active:
            return True, "Recording already running"

        try:
            folder, stamp = self.prepare_session()
        except FileNotFoundError as error:
            return False, str(error)

        self._current_file = folder / f"{self._serial()}_{stamp}.{self.format_extension}"

        try:
            if self.settings.restart_session:
                self.install.restart()
            else:
                self.install.launch()
        except OSError as error:  # pragma: no cover - host dependent
            return False, f"Could not start the session: {error}"

        self._active = True
        return True, f"Recording to {folder}"

    def stop(self) -> Tuple[bool, str]:
        if not self._active:
            return True, "Recording is not running"
        # Clearing the path means the next session will not record; the running one
        # stops when its session ends (the recorder closes the container).
        self._write_settings("")
        try:
            if self.settings.restart_session:
                self.install.restart()
        except OSError as error:  # pragma: no cover
            return False, f"Could not stop the session: {error}"
        self._active = False
        return True, "Recording stopped"

    def mark_stopped(self) -> None:
        """Called when the session is killed from outside this object."""
        self._active = False

    def toggle(self) -> Tuple[bool, str]:
        return self.stop() if self._active else self.start()

    def newest_file(self) -> Optional[Path]:
        """QtScrcpy names the file itself, so report what is really on disk."""
        found: List[Path] = []
        try:
            for base in {self.folder, self._folder}:
                if base is None:
                    continue
                found.extend(
                    path for path in base.rglob(f"*.{self.format_extension}") if path.is_file()
                )
        except OSError:
            found = []
        if not found:
            return self._current_file
        # name breaks the tie: two recordings started in the same second get the
        # same mtime, and the file name carries the QtScrcpy timestamp
        return max(found, key=lambda path: (path.stat().st_mtime, path.name))

    def status(self) -> str:
        if self._active:
            found = self.newest_file()
            name = found.name if found else "recording"
            return f"Recording - {name}"
        return "Not recording"
