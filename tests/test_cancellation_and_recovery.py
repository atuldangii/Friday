"""
Regression tests for task cancellation, emergency stop recovery, and wake-word listening resumption.
Verifies that cancelling a task mid-execution never leaves FRIDAY deaf or unable to run new commands.
"""

import os
from unittest.mock import MagicMock, patch
import pytest

os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PySide6.QtWidgets import QApplication
from core.assistant import FridayCore
from ui.main_window import MainWindow
from voice.wake_word import WakeWordDetector


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def test_wake_word_detector_resume_restarts_after_stop():
    """Stopping WakeWordDetector and calling resume() must restart listening, not stay dead."""
    det = WakeWordDetector(on_wake_detected=lambda cmd=None: None)
    with patch.object(det, "_listen_loop"):
        det.start()
        assert det.is_running() is True

        det.stop()
        assert det._running is False
        assert det.is_running() is False

        det.resume()
        assert det._running is True
        assert det.is_running() is True

        det.stop()


def test_friday_core_cancel_task_keeps_listening_and_allows_next_command():
    """After cancel_current_task(), FRIDAY continues listening and executes subsequent commands."""
    core = FridayCore()
    core.tts = MagicMock()
    core.wake_detector = MagicMock()
    core.wake_detector._running = True
    core.wake_detector.is_running.return_value = True

    # Simulate cancelling a task
    core.security.trigger_emergency_stop()
    core.cancel_current_task()

    assert core.security.is_emergency_stop_active() is False
    assert core.planner._is_cancelled is True
    core.tts.stop.assert_called_once()
    core.wake_detector.resume.assert_called()

    # Subsequent command must work without saying 'clear stop'
    reply = core.process_command("what is 10 plus 5")
    assert "15" in reply


def test_friday_core_new_command_recovers_from_emergency_stop():
    """Issuing a new explicit command after emergency stop clears the halt and executes."""
    core = FridayCore()
    core.tts = MagicMock()

    core.security.trigger_emergency_stop()
    assert core.security.is_emergency_stop_active() is True

    reply = core.process_command("what is 20 percent of 150")
    assert core.security.is_emergency_stop_active() is False
    assert "30" in reply


def test_main_window_cancel_and_emergency_stop_recovery(qapp):
    """MainWindow Cancel Task keeps FRIDAY ready, and Resume recovers after Emergency Stop."""
    core = FridayCore()
    core.tts = MagicMock()
    with patch.object(core.wake_detector, "_listen_loop"), \
         patch("core.hotkey.GlobalHotkeyListener.start"):
        win = MainWindow(core)

        # 1. Cancel Task keeps listening active and state ready
        win._cancel_current_task()
        assert core.security.is_emergency_stop_active() is False
        assert core.wake_detector._running is True
        assert "Ready" in win._status_ready_val.text()

        # 2. Emergency Stop halts, then _enable_listening() fully recovers
        win._trigger_emergency_stop()
        assert core.security.is_emergency_stop_active() is True
        assert core.wake_detector._running is False
        assert win.overlay.state_badge.text() == "STOPPED"

        win._enable_listening()
        assert core.security.is_emergency_stop_active() is False
        assert core.wake_detector._running is True
        assert "Ready" in win._status_ready_val.text()

        win.cleanup()


def test_main_window_execute_text_uses_async_signal(qapp):
    """_execute_text must emit run_command_signal instead of blocking the GUI thread."""
    core = FridayCore()
    with patch.object(core.wake_detector, "_listen_loop"), \
         patch("core.hotkey.GlobalHotkeyListener.start"):
        win = MainWindow(core)
        received = []
        win.run_command_signal.connect(lambda txt: received.append(txt))

        # Disconnect real worker briefly to assert pure signal emission
        win.run_command_signal.disconnect(win.worker.handle_command)
        win._execute_text("hello friday")
        assert received == ["hello friday"]

        win.cleanup()
