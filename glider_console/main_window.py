from __future__ import annotations

import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressDialog,
    QPushButton,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from . import config_loader
from .button_panel import ButtonPanel
from .serial_link import SerialLink, list_ports
from .zmodem_transfer import ZmodemTransfer

BAUD_RATES = ["115200", "57600", "38400", "19200", "9600"]
LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
MAX_HISTORY = 200

# "Take Control": wait for the glider's boot prompt that says it's listening
# for a Control-C, only then send one (resending periodically in case the
# first is mistimed), wait for its "heard it" confirmation, send a carriage
# return and let things settle onto a fresh prompt, then send "callback 30".
TAKE_CONTROL_PROMPT_TEXT = "to type a control-C to terminate the sequence"
TAKE_CONTROL_PROMPT_TIMEOUT_MS = 90000
TAKE_CONTROL_CONFIRM_TEXT = "Heard a Control-C"
TAKE_CONTROL_FOLLOWUP_COMMAND = "callback 30"
TAKE_CONTROL_RESEND_MS = 3000
TAKE_CONTROL_MAX_ATTEMPTS = 6
TAKE_CONTROL_TIMEOUT_MS = 20000
# After the "heard it" confirmation, the glider is still printing boot-time
# chatter (BOOT WARNING lines, proglet startup, ...) and isn't actually at an
# idle GliderDos prompt yet. Send a bare carriage return first to force a
# fresh prompt, then wait a bit before sending the real command -- sending it
# right away risks it landing mid-boot-chatter and being lost or garbled.
TAKE_CONTROL_SETTLE_MS = 2000

# Keys that should keep their normal meaning on whatever widget has focus
# (moving focus, closing a dialog) instead of being redirected into the
# command line as type-ahead. Return/Enter is deliberately NOT here: pressing
# it anywhere should send whatever's on the command line (even if empty) to
# the glider, not re-trigger whichever button last had focus.
TYPE_AHEAD_IGNORE_KEYS = {
    Qt.Key_Tab,
    Qt.Key_Backtab,
    Qt.Key_Escape,
}


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Glider Console")
        self.resize(1200, 760)

        self._link = SerialLink()
        self._link.data_received.connect(self._on_data_received)
        self._link.connected.connect(self._on_connected)
        self._link.disconnected.connect(self._on_disconnected)
        self._link.error.connect(self._on_error)

        self._log_file = None
        self._history: list[str] = []
        self._history_index = 0

        self._zmodem: ZmodemTransfer | None = None
        self._zmodem_progress: QProgressDialog | None = None

        self._take_control_active = False
        self._take_control_phase = None  # None | "wait_prompt" | "wait_confirm"
        self._take_control_buffer = ""
        self._take_control_attempts = 0
        self._take_control_prompt_timer = QTimer(self)
        self._take_control_prompt_timer.setSingleShot(True)
        self._take_control_prompt_timer.setInterval(TAKE_CONTROL_PROMPT_TIMEOUT_MS)
        self._take_control_prompt_timer.timeout.connect(self._take_control_prompt_timeout)
        self._take_control_resend_timer = QTimer(self)
        self._take_control_resend_timer.setInterval(TAKE_CONTROL_RESEND_MS)
        self._take_control_resend_timer.timeout.connect(self._take_control_resend)
        self._take_control_timeout_timer = QTimer(self)
        self._take_control_timeout_timer.setSingleShot(True)
        self._take_control_timeout_timer.setInterval(TAKE_CONTROL_TIMEOUT_MS)
        self._take_control_timeout_timer.timeout.connect(self._take_control_timeout)
        self._take_control_settle_timer = QTimer(self)
        self._take_control_settle_timer.setSingleShot(True)
        self._take_control_settle_timer.setInterval(TAKE_CONTROL_SETTLE_MS)
        self._take_control_settle_timer.timeout.connect(self._take_control_send_followup)

        self._build_ui()
        self._refresh_ports()
        self._load_buttons()

        # Type anywhere in the window and it lands in the command line,
        # regardless of which button or control last took focus.
        QApplication.instance().installEventFilter(self)

    # ---- UI construction -------------------------------------------------

    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        root.addLayout(self._build_connection_bar())

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._build_terminal_side())
        self.button_panel = ButtonPanel()
        self.button_panel.send_command.connect(self._send_command)
        self.button_panel.fill_command.connect(self._fill_command)
        self.button_panel.send_raw.connect(self._send_raw)
        self.button_panel.run_action.connect(self._on_run_action)
        splitter.addWidget(self.button_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        root.addWidget(splitter)

    def _build_connection_bar(self) -> QHBoxLayout:
        bar = QHBoxLayout()

        bar.addWidget(QLabel("Port:"))
        self.port_combo = QComboBox()
        self.port_combo.setEditable(True)
        self.port_combo.setMinimumWidth(220)
        self.port_combo.setToolTip(
            "Pick a detected port, or type a path by hand, e.g. /dev/ttyGLIDER "
            "or ~/glider -- a virtual/socat port usually won't show up in the "
            "auto-detected list below."
        )
        bar.addWidget(self.port_combo)

        refresh_button = QPushButton("Refresh")
        refresh_button.clicked.connect(self._refresh_ports)
        bar.addWidget(refresh_button)

        bar.addWidget(QLabel("Baud:"))
        self.baud_combo = QComboBox()
        self.baud_combo.addItems(BAUD_RATES)
        self.baud_combo.setCurrentText("115200")
        bar.addWidget(self.baud_combo)

        self.connect_button = QPushButton("Connect")
        self.connect_button.clicked.connect(self._toggle_connection)
        bar.addWidget(self.connect_button)

        self.break_button = QPushButton("Ctrl-C (Break)")
        self.break_button.setToolTip(
            "Sends a raw Ctrl-C (0x03) immediately — interrupts the glider's "
            "boot-up loop / breaks into the Pico boot shell. Typing Ctrl+C in the "
            "command box below does NOT do this (your OS treats that as Copy)."
        )
        self.break_button.setStyleSheet(
            "QPushButton { background-color: #b00000; color: white; font-weight: bold; }"
        )
        self.break_button.clicked.connect(lambda: self._send_raw("\x03", "Ctrl-C"))
        bar.addWidget(self.break_button)

        self.take_control_button = QPushButton("Take Control")
        self.take_control_button.setToolTip(
            "For right after power-up or surfacing: waits for the glider's boot "
            f"prompt ('...{TAKE_CONTROL_PROMPT_TEXT}'), only then sends Ctrl-C "
            f"(retrying every {TAKE_CONTROL_RESEND_MS // 1000}s), waits for it to print "
            f"'{TAKE_CONTROL_CONFIRM_TEXT}', sends a carriage return to settle onto a "
            f"fresh prompt, then after {TAKE_CONTROL_SETTLE_MS // 1000}s automatically "
            f"sends '{TAKE_CONTROL_FOLLOWUP_COMMAND}'."
        )
        self.take_control_button.setStyleSheet(
            "QPushButton { background-color: #005a8d; color: white; font-weight: bold; }"
        )
        self.take_control_button.clicked.connect(self._start_take_control)
        bar.addWidget(self.take_control_button)

        self.status_label = QLabel("Disconnected")
        self.status_label.setStyleSheet("color: #b00000; font-weight: bold;")
        bar.addWidget(self.status_label)

        bar.addStretch(1)

        self.log_checkbox = QCheckBox("Log session to file")
        self.log_checkbox.toggled.connect(self._toggle_logging)
        bar.addWidget(self.log_checkbox)

        reload_button = QPushButton("Reload Buttons")
        reload_button.clicked.connect(self._load_buttons)
        bar.addWidget(reload_button)

        return bar

    def _build_terminal_side(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(0, 0, 0, 0)

        self.terminal = QPlainTextEdit()
        self.terminal.setReadOnly(True)
        self.terminal.setFont(QFont("DejaVu Sans Mono", 10))
        self.terminal.setMaximumBlockCount(10000)
        layout.addWidget(self.terminal)

        input_row = QHBoxLayout()
        self.command_input = QLineEdit()
        self.command_input.setFont(QFont("DejaVu Sans Mono", 10))
        self.command_input.setPlaceholderText("Type a command and press Enter...")
        self.command_input.returnPressed.connect(self._send_from_input)
        input_row.addWidget(self.command_input)

        self.send_button = QPushButton("Send")
        self.send_button.clicked.connect(self._send_from_input)
        input_row.addWidget(self.send_button)

        layout.addLayout(input_row)
        return container

    # ---- connection handling ---------------------------------------------

    def _refresh_ports(self) -> None:
        current = self.port_combo.currentText()
        self.port_combo.clear()
        ports = list_ports()  # USB-to-serial adapters sorted first
        self.port_combo.addItems(ports)
        if current:
            # Keep whatever was already connected or hand-typed (e.g. a
            # virtual/socat port like /dev/ttyGLIDER that never shows up in
            # the auto-detected list) selected, rather than clobbering it.
            self.port_combo.setCurrentText(current)
        elif ports:
            # Otherwise default to the top entry, which is a USB adapter
            # (e.g. the Freewave dongle) if one is plugged in.
            self.port_combo.setCurrentIndex(0)

    def _toggle_connection(self) -> None:
        if self._link.is_open:
            self._link.close()
            return
        port = self.port_combo.currentText()
        if not port:
            QMessageBox.warning(self, "No port selected", "Select a serial port first.")
            return
        baud = int(self.baud_combo.currentText())
        self._link.open(port, baud)

    def _on_connected(self, port: str) -> None:
        self.status_label.setText(f"Connected: {port}")
        self.status_label.setStyleSheet("color: #007000; font-weight: bold;")
        self.connect_button.setText("Disconnect")
        self._append_terminal(f"\n--- Connected to {port} ---\n", is_system=True)

    def _on_disconnected(self) -> None:
        self.status_label.setText("Disconnected")
        self.status_label.setStyleSheet("color: #b00000; font-weight: bold;")
        self.connect_button.setText("Connect")
        self._append_terminal("\n--- Disconnected ---\n", is_system=True)
        if self._take_control_active:
            self._cancel_take_control()

    def _on_error(self, message: str) -> None:
        QMessageBox.critical(self, "Serial error", message)

    # ---- command sending ---------------------------------------------------

    def _send_command(self, command: str) -> None:
        if not self._link.is_open:
            QMessageBox.warning(self, "Not connected", "Connect to the glider first.")
            return
        self._link.send(command + "\r")
        self._append_terminal(command + "\n", is_sent=True)
        self._remember(command)

    def _send_raw(self, raw_text: str, label: str) -> None:
        """Send exact bytes with no carriage return added (e.g. Ctrl-C)."""
        if not self._link.is_open:
            QMessageBox.warning(self, "Not connected", "Connect to the glider first.")
            return
        self._link.send(raw_text)
        self._append_terminal(f"[sent {label}]\n", is_sent=True)

    # ---- Zmodem file transfer (runs sz/rz directly on the serial port) ----

    def _on_run_action(self, action: str) -> None:
        if action == "zmodem_send":
            self._start_zmodem_send()
        elif action == "zmodem_receive":
            self._start_zmodem_receive()
        else:
            QMessageBox.warning(self, "Unknown action", f"No handler for action {action!r}.")

    def _start_zmodem_send(self) -> None:
        if not self._link.is_open:
            QMessageBox.warning(self, "Not connected", "Connect to the glider first.")
            return
        if self._zmodem is not None:
            QMessageBox.warning(self, "Transfer in progress", "A Zmodem transfer is already running.")
            return
        files, _ = QFileDialog.getOpenFileNames(self, "Select file(s) to send to the glider")
        if not files:
            return
        reply = QMessageBox.question(
            self,
            "Send via Zmodem",
            "Make sure you've already sent 'zr' to the glider so it's waiting "
            "to receive, then continue to send:\n\n" + "\n".join(files),
        )
        if reply != QMessageBox.Yes:
            return
        self._run_zmodem(
            lambda t: t.start_send(self._link.port_path, files),
            f"Sending {len(files)} file(s)...",
        )

    def _start_zmodem_receive(self) -> None:
        if not self._link.is_open:
            QMessageBox.warning(self, "Not connected", "Connect to the glider first.")
            return
        if self._zmodem is not None:
            QMessageBox.warning(self, "Transfer in progress", "A Zmodem transfer is already running.")
            return
        dest_dir = QFileDialog.getExistingDirectory(
            self, "Choose a folder to save the received file(s) into"
        )
        if not dest_dir:
            return
        reply = QMessageBox.question(
            self,
            "Receive via Zmodem",
            "Make sure you've already sent 'zs <filename>' to the glider so "
            f"it's sending, then continue to receive into:\n\n{dest_dir}",
        )
        if reply != QMessageBox.Yes:
            return
        self._run_zmodem(
            lambda t: t.start_receive(self._link.port_path, dest_dir),
            "Waiting to receive...",
        )

    def _run_zmodem(self, starter, status_text: str) -> None:
        # Hand the device over to sz/rz: stop our own reads so they don't
        # race the subprocess for incoming bytes, and block anything else
        # from writing to the port until it's done.
        self._link.pause_reading()
        self._set_transfer_controls_enabled(False)

        self._zmodem = ZmodemTransfer(self)
        self._zmodem.output.connect(self._on_zmodem_output)
        self._zmodem.finished.connect(self._on_zmodem_finished)

        self._zmodem_progress = QProgressDialog(status_text, "Cancel", 0, 0, self)
        self._zmodem_progress.setWindowModality(Qt.WindowModal)
        self._zmodem_progress.canceled.connect(self._zmodem.cancel)

        self._append_terminal(f"[Zmodem: {status_text}]\n", is_system=True)
        starter(self._zmodem)
        self._zmodem_progress.show()

    def _on_zmodem_output(self, line: str) -> None:
        self._append_terminal(f"[zmodem] {line}\n", is_system=True)
        if self._zmodem_progress is not None:
            self._zmodem_progress.setLabelText(line)

    def _on_zmodem_finished(self, success: bool, message: str) -> None:
        if self._zmodem_progress is not None:
            self._zmodem_progress.close()
            self._zmodem_progress = None
        self._append_terminal(f"[Zmodem: {message}]\n", is_system=True)
        self._zmodem = None
        self._set_transfer_controls_enabled(True)
        self._link.resume_reading()
        if success:
            QMessageBox.information(self, "Zmodem transfer", message)
        else:
            QMessageBox.warning(self, "Zmodem transfer", message)

    def _set_transfer_controls_enabled(self, enabled: bool) -> None:
        self.command_input.setEnabled(enabled)
        self.send_button.setEnabled(enabled)
        self.button_panel.setEnabled(enabled)
        self.connect_button.setEnabled(enabled)
        self.break_button.setEnabled(enabled)
        self.take_control_button.setEnabled(enabled)

    # ---- take control (wait for boot prompt, Ctrl-C, wait, callback 30) ----

    def _start_take_control(self) -> None:
        if not self._link.is_open:
            QMessageBox.warning(self, "Not connected", "Connect to the glider first.")
            return
        if self._take_control_active:
            return
        self._take_control_active = True
        self._take_control_phase = "wait_prompt"
        self._take_control_buffer = ""
        self.take_control_button.setEnabled(False)
        self.take_control_button.setText("Take Control (watching for boot prompt…)")
        self._append_terminal(
            "[Take Control: watching for the glider's boot prompt before sending Ctrl-C...]\n",
            is_system=True,
        )
        self._take_control_prompt_timer.start()

    def _take_control_begin_sending(self) -> None:
        self._take_control_prompt_timer.stop()
        self._take_control_phase = "wait_confirm"
        self._take_control_buffer = ""
        self._take_control_attempts = 0
        self.take_control_button.setText("Take Control (sending Ctrl-C…)")
        self._append_terminal(
            "[Take Control: boot prompt seen, sending Ctrl-C...]\n", is_system=True
        )
        self._take_control_send_break()
        self._take_control_resend_timer.start()
        self._take_control_timeout_timer.start()

    def _take_control_send_break(self) -> None:
        self._take_control_attempts += 1
        self._link.send("\x03")

    def _take_control_resend(self) -> None:
        if self._take_control_attempts >= TAKE_CONTROL_MAX_ATTEMPTS:
            self._take_control_resend_timer.stop()
            return
        self._take_control_send_break()

    def _take_control_prompt_timeout(self) -> None:
        self._take_control_active = False
        self._take_control_phase = None
        self.take_control_button.setEnabled(True)
        self.take_control_button.setText("Take Control")
        QMessageBox.warning(
            self,
            "Take Control",
            f"Did not see the glider's boot prompt ('...{TAKE_CONTROL_PROMPT_TEXT}') "
            f"within {TAKE_CONTROL_PROMPT_TIMEOUT_MS // 1000}s. It may already be past "
            "that point, already running a mission, or not rebooting at all — check "
            "the terminal and try again if needed.",
        )

    def _take_control_timeout(self) -> None:
        self._take_control_resend_timer.stop()
        self._take_control_active = False
        self._take_control_phase = None
        self.take_control_button.setEnabled(True)
        self.take_control_button.setText("Take Control")
        QMessageBox.warning(
            self,
            "Take Control",
            f"Did not see '{TAKE_CONTROL_CONFIRM_TEXT}' from the glider within "
            f"{TAKE_CONTROL_TIMEOUT_MS // 1000}s of sending Ctrl-C — check the "
            "terminal and try again if needed.",
        )

    def _take_control_succeed(self) -> None:
        self._take_control_phase = "settling"
        self._take_control_resend_timer.stop()
        self._take_control_timeout_timer.stop()
        self.take_control_button.setText("Take Control (waiting for prompt…)")
        self._link.send("\r")
        self._append_terminal("[Take Control: Ctrl-C heard, waiting for a fresh prompt...]\n", is_system=True)
        self._take_control_settle_timer.start()

    def _take_control_send_followup(self) -> None:
        self._take_control_active = False
        self._take_control_phase = None
        self.take_control_button.setEnabled(True)
        self.take_control_button.setText("Take Control")
        self._link.send(TAKE_CONTROL_FOLLOWUP_COMMAND + "\r")
        self._append_terminal(TAKE_CONTROL_FOLLOWUP_COMMAND + "\n", is_sent=True)
        self._remember(TAKE_CONTROL_FOLLOWUP_COMMAND)

    def _cancel_take_control(self) -> None:
        self._take_control_active = False
        self._take_control_phase = None
        self._take_control_prompt_timer.stop()
        self._take_control_resend_timer.stop()
        self._take_control_timeout_timer.stop()
        self._take_control_settle_timer.stop()
        self.take_control_button.setEnabled(True)
        self.take_control_button.setText("Take Control")

    def _fill_command(self, command: str) -> None:
        self.command_input.setText(command)
        self.command_input.setFocus()
        self.command_input.setCursorPosition(len(command))

    def _send_from_input(self) -> None:
        text = self.command_input.text()
        self.command_input.clear()
        if text:
            self._send_command(text)
        else:
            # A bare Enter still sends a carriage return (e.g. to get a
            # fresh GliderShell> prompt) -- just not worth remembering.
            if not self._link.is_open:
                QMessageBox.warning(self, "Not connected", "Connect to the glider first.")
                return
            self._link.send("\r")
            self._append_terminal("\n", is_sent=True)

    def _remember(self, command: str) -> None:
        self._history.append(command)
        if len(self._history) > MAX_HISTORY:
            self._history.pop(0)
        self._history_index = len(self._history)

    def eventFilter(self, obj, event):  # noqa: N802 (Qt override)
        if event.type() == event.Type.KeyPress:
            # Don't hijack keys meant for a modal dialog (e.g. Enter/Escape
            # on a QMessageBox's OK button) -- only redirect within the
            # main window itself.
            if QApplication.activeModalWidget() is not None:
                return super().eventFilter(obj, event)
            if obj is self.command_input:
                if event.key() == Qt.Key_Up:
                    self._history_step(-1)
                    return True
                if event.key() == Qt.Key_Down:
                    self._history_step(1)
                    return True
            elif self._is_type_ahead_key(event):
                self._redirect_keystroke(event)
                return True
        return super().eventFilter(obj, event)

    def _redirect_keystroke(self, event) -> None:
        """Apply a keypress that landed on some other widget (a button, a
        checkbox, the terminal view, ...) to the command line instead, and
        move focus there. Applied directly rather than re-sent through Qt,
        since re-sending would just route back through this same
        application-wide filter (and an unaccepted key event bubbles back up
        the widget tree on top of that)."""
        self.command_input.setFocus()
        key = event.key()
        if key == Qt.Key_Backspace:
            self.command_input.backspace()
        elif key == Qt.Key_Delete:
            self.command_input.del_()
        elif key in (Qt.Key_Return, Qt.Key_Enter):
            self._send_from_input()
        else:
            text = event.text()
            if text:
                self.command_input.insert(text)

    def _is_type_ahead_key(self, event) -> bool:
        """Whether a keypress on some other widget should be redirected
        into the command line instead of being handled where it landed."""
        if event.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
            return False
        key = event.key()
        if key in (Qt.Key_Backspace, Qt.Key_Delete, Qt.Key_Return, Qt.Key_Enter):
            return True
        if key in TYPE_AHEAD_IGNORE_KEYS:
            return False
        text = event.text()
        return bool(text) and text.isprintable()

    def _history_step(self, direction: int) -> None:
        if not self._history:
            return
        self._history_index = max(0, min(len(self._history), self._history_index + direction))
        if self._history_index == len(self._history):
            self.command_input.clear()
        else:
            self.command_input.setText(self._history[self._history_index])

    # ---- terminal / logging ------------------------------------------------

    def _on_data_received(self, chunk: bytes) -> None:
        text = chunk.decode("latin-1", errors="replace")
        self._append_terminal(text)
        if self._take_control_active:
            self._take_control_buffer = (self._take_control_buffer + text)[-4000:]
            if self._take_control_phase == "wait_prompt":
                if TAKE_CONTROL_PROMPT_TEXT in self._take_control_buffer:
                    self._take_control_begin_sending()
            elif self._take_control_phase == "wait_confirm":
                if TAKE_CONTROL_CONFIRM_TEXT in self._take_control_buffer:
                    self._take_control_succeed()

    def _append_terminal(self, text: str, is_sent: bool = False, is_system: bool = False) -> None:
        cursor = self.terminal.textCursor()
        cursor.movePosition(QTextCursor.End)
        self.terminal.setTextCursor(cursor)
        self.terminal.insertPlainText(text)
        self.terminal.ensureCursorVisible()
        if self._log_file is not None:
            tag = ">> " if is_sent else ("## " if is_system else "")
            self._log_file.write(tag + text)
            self._log_file.flush()

    def _toggle_logging(self, enabled: bool) -> None:
        if enabled:
            LOG_DIR.mkdir(exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            log_path = LOG_DIR / f"session-{stamp}.log"
            self._log_file = open(log_path, "a", encoding="utf-8")
            self._append_terminal(f"\n--- Logging to {log_path} ---\n", is_system=True)
        else:
            if self._log_file is not None:
                self._log_file.close()
            self._log_file = None

    # ---- buttons ------------------------------------------------------------

    def _load_buttons(self) -> None:
        try:
            groups = config_loader.load_buttons()
        except config_loader.ConfigError as exc:
            QMessageBox.critical(self, "Button config error", str(exc))
            return
        self.button_panel.set_groups(groups)

    def closeEvent(self, event) -> None:  # noqa: N802 (Qt override)
        self._link.close()
        if self._log_file is not None:
            self._log_file.close()
        super().closeEvent(event)
