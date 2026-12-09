"""Runs the lrzsz sz/rz binaries directly against the glider's serial
device for Zmodem file transfers.

The console's own SerialLink must have its background reader paused (see
SerialLink.pause_reading/resume_reading) for the duration of the transfer,
so sz/rz have the device to themselves -- this mirrors how terminal
programs like minicom hand a serial line off to an external protocol.
"""
from __future__ import annotations

import shutil

from PySide6.QtCore import QObject, QProcess, Signal

SZ_BINARY = "sz"
RZ_BINARY = "rz"


class ZmodemTransfer(QObject):
    """One Zmodem send or receive. Create a new instance per transfer."""

    output = Signal(str)  # a line of progress/log text
    finished = Signal(bool, str)  # (success, summary message)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._process: QProcess | None = None

    @property
    def is_running(self) -> bool:
        return self._process is not None and self._process.state() != QProcess.NotRunning

    def start_send(self, device_path: str, file_paths: list[str]) -> None:
        """Push local files to the glider. Send 'zr' to the glider first so
        it's waiting to receive."""
        self._start(SZ_BINARY, ["-b", *file_paths], device_path)

    def start_receive(self, device_path: str, dest_dir: str) -> None:
        """Pull file(s) the glider is sending into dest_dir. Send
        'zs <filename>' to the glider first so it starts sending."""
        self._start(RZ_BINARY, ["-b", "-y"], device_path, cwd=dest_dir)

    def cancel(self) -> None:
        if self._process is not None and self._process.state() != QProcess.NotRunning:
            self._process.kill()

    def _start(
        self, binary: str, args: list[str], device_path: str, cwd: str | None = None
    ) -> None:
        if shutil.which(binary) is None:
            self.finished.emit(
                False, f"'{binary}' not found. Install it (Debian/Ubuntu: apt install lrzsz)."
            )
            return

        process = QProcess(self)
        if cwd:
            process.setWorkingDirectory(cwd)
        # Bind the subprocess's stdin/stdout straight to the serial device,
        # the same way `sz file < /dev/ttyUSB0 > /dev/ttyUSB0` would from a
        # shell -- sz/rz speak raw Zmodem over whatever they find there.
        process.setStandardInputFile(device_path)
        process.setStandardOutputFile(device_path)
        process.readyReadStandardError.connect(lambda: self._on_stderr(process))
        process.finished.connect(self._on_finished)
        process.errorOccurred.connect(self._on_error)
        self._process = process
        process.start(binary, args)

    def _on_stderr(self, process: QProcess) -> None:
        chunk = bytes(process.readAllStandardError()).decode("utf-8", errors="replace")
        # sz/rz redraw their progress line with \r rather than \n.
        for line in chunk.replace("\r", "\n").splitlines():
            line = line.strip()
            if line:
                self.output.emit(line)

    def _on_finished(self, exit_code: int, exit_status: QProcess.ExitStatus) -> None:
        if self._process is None:
            return  # already reported via _on_error
        self._process = None
        success = exit_code == 0 and exit_status == QProcess.ExitStatus.NormalExit
        message = (
            "Transfer complete."
            if success
            else f"Transfer failed (sz/rz exit code {exit_code})."
        )
        self.finished.emit(success, message)

    def _on_error(self, error: QProcess.ProcessError) -> None:
        # For a crash, finished() still fires afterward and reports it; only
        # report here for FailedToStart, which finished() never follows.
        if self._process is None or error != QProcess.ProcessError.FailedToStart:
            return
        self._process = None
        self.finished.emit(False, f"Could not run transfer: {error}")
