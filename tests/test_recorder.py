"""Recording: options written for the next session, timestamped grouping."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

import pytest

from pubgm_overlay.config import RecordingSettings
from pubgm_overlay.qtscrcpy import UserDataIni
from pubgm_overlay.recorder import Recorder


@dataclass
class FakeInstall:
    """Stand-in for ``QtScrcpyInstall``: only what the recorder touches."""

    userdata_ini: Path
    serial: Optional[str] = "SERIAL"
    launched: int = 0
    restarted: int = 0

    def launch(self) -> None:
        self.launched += 1

    def restart(self) -> None:
        self.restarted += 1


@pytest.fixture
def install(tmp_path):
    ini = tmp_path / "share" / "config" / "userdata.ini"
    ini.parent.mkdir(parents=True)
    ini.write_text("[common]\nMaxFps=60\n", encoding="utf-8")
    return FakeInstall(userdata_ini=ini)


@pytest.fixture
def settings(tmp_path):
    return RecordingSettings(enabled=True, folder=str(tmp_path / "rec"))


def _ini(install) -> UserDataIni:
    return UserDataIni(install.userdata_ini)


def test_prepare_session_writes_options_without_starting(install, settings):
    recorder = Recorder(install, settings)

    folder, stamp = recorder.prepare_session()

    assert install.launched == 0 and install.restarted == 0
    assert folder.name == stamp and folder.is_dir()
    ini = _ini(install)
    assert ini.get("RecordPath") == str(folder)
    assert ini.get("RecordScreen") == "false"
    assert ini.get("RecordBackGround") == "false"
    assert ini.get("MaxFps") == "60"          # untouched keys survive


def test_prepare_session_respects_the_folder_option(install, settings):
    settings.session_folders = False
    recorder = Recorder(install, settings)

    folder, _stamp = recorder.prepare_session()

    assert folder == Path(settings.folder)
    assert _ini(install).get("RecordPath") == str(folder)


def test_start_records_and_restarts_the_session(install, settings):
    settings.background = True
    settings.record_screen = True
    recorder = Recorder(install, settings)

    ok, message = recorder.start()

    assert ok is True and "rec" in message
    assert recorder.active is True
    assert install.restarted == 1 and install.launched == 0
    ini = _ini(install)
    assert ini.get("RecordBackGround") == "true"
    assert ini.get("RecordScreen") == "true"


def test_start_can_launch_a_new_session(install, settings):
    settings.restart_session = False
    recorder = Recorder(install, settings)

    recorder.start()

    assert install.launched == 1 and install.restarted == 0


def test_disable_clears_the_path_so_the_next_session_is_clean(install, settings):
    recorder = Recorder(install, settings)
    recorder.prepare_session()

    recorder.disable()

    assert _ini(install).get("RecordPath") == ""
    assert recorder.active is False


def test_missing_user_data_is_reported(install, settings):
    import shutil

    shutil.rmtree(install.userdata_ini.parent)
    recorder = Recorder(install, settings)

    ok, message = recorder.start()

    assert ok is False
    assert "user data not found" in message


def test_stop_clears_the_path_and_restarts(install, settings):
    recorder = Recorder(install, settings)
    recorder.start()
    install.restarted = 0

    ok, _message = recorder.stop()

    assert ok is True
    assert recorder.active is False
    assert _ini(install).get("RecordPath") == ""
    assert install.restarted == 1


def test_status_reports_the_newest_file(install, settings):
    recorder = Recorder(install, settings)
    folder, _stamp = recorder.prepare_session()
    oldest = folder / "SERIAL_20260101_000000_000.mp4"
    newest = folder / "SERIAL_20260102_000000_000.mp4"
    oldest.write_bytes(b"")
    newest.write_bytes(b"")
    # explicit mtimes: the file system may report the same second for both writes
    os.utime(oldest, (1_767_225_600, 1_767_225_600))
    os.utime(newest, (1_767_225_600 + 86_400, 1_767_225_600 + 86_400))
    recorder._current_file = None          # QtScrcpy names the file, not us
    recorder._active = True

    status = recorder.status()

    assert newest.name in status


def test_second_start_is_a_no_op(install, settings):
    recorder = Recorder(install, settings)
    recorder.start()

    ok, message = recorder.start()

    assert ok is True and "already" in message
    assert install.restarted == 1


def test_mark_stopped_only_updates_the_flag(install, settings):
    recorder = Recorder(install, settings)
    recorder.start()

    recorder.mark_stopped()

    assert recorder.active is False
    assert _ini(install).get("RecordPath") != ""   # file still being finalized
