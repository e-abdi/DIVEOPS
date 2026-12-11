"""Background serial I/O for the glider console.

Owns the pyserial connection on its own thread so reading never blocks the
GUI. The glider's GliderDOS console runs over a Freewave radio link at
115200-8N1 with no flow control, and expects commands terminated with a
bare carriage return (no line feed).
"""
from __future__ import annotations

import os
import re

import serial
import serial.tools.list_ports
from PySide6.QtCore import QObject, QThread, Signal


def _is_usb(port: serial.tools.list_ports_common.ListPortInfo) -> bool:
    if port.vid is not None:
        return True
    device = port.device or ""
    description = port.description or ""
    return "ttyUSB" in device or "ttyACM" in device or "USB" in description


def _device_sort_key(device: str) -> tuple[str, int]:
    """Natural-sort key so ttyUSB0 < ttyUSB2 < ttyUSB10, instead of comparing
    device names as plain strings (which would put ttyUSB10 before ttyUSB2,
    and gives no guarantee ttyUSB0 sorts before ttyUSB3)."""
    match = re.search(r"(\d+)$", device)
    if match:
        return (device[: match.start()], int(match.group(1)))
    return (device, -1)


def _virtual_ports(dev_dir: str = "/dev") -> list[str]:
    """Fixed-name virtual ports (e.g. /dev/ttyGLIDER) that a `socat`
    bridge exposes as a symlink into /dev/pts. pyserial's own enumeration
    is sysfs-based and only finds real hardware ttys, so these never show
    up in serial.tools.list_ports.comports() -- scan for them here."""
    found = []
    try:
        names = os.listdir(dev_dir)
    except OSError:
        return found
    for name in names:
        path = os.path.join(dev_dir, name)
        if not os.path.islink(path):
            continue
        try:
            target = os.readlink(path)
        except OSError:
            continue
        if target.startswith("/dev/pts/") or target.startswith("pts/"):
            found.append(path)
    return found


def list_ports() -> list[str]:
    """Serial ports, USB-to-serial adapters (the Freewave dongle) first,
    lowest-numbered device first among those, then any virtual ports
    (e.g. a socat-bridged /dev/ttyGLIDER) at the end."""
    ports = list(serial.tools.list_ports.comports())
    ports.sort(key=lambda p: (not _is_usb(p), _device_sort_key(p.device or "")))
    devices = [p.device for p in ports]
    devices.extend(v for v in _virtual_ports() if v not in devices)
    return devices


class SerialLink(QObject):
    data_received = Signal(bytes)
    connected = Signal(str)
    disconnected = Signal()
    error = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self._serial: serial.Serial | None = None
        self._thread: QThread | None = None
        self._reader: _ReaderWorker | None = None

    @property
    def is_open(self) -> bool:
        return self._serial is not None and self._serial.is_open

    @property
    def port_path(self) -> str | None:
        """The OS device path of the currently open port (e.g. /dev/ttyUSB0),
        for handing off to an external process such as sz/rz during a
        Zmodem transfer. None if not connected."""
        return self._serial.port if self._serial is not None else None

    def open(self, port: str, baud: int) -> None:
        if self.is_open:
            self.close()
        try:
            self._serial = serial.Serial(
                port=port,
                baudrate=baud,
                bytesize=serial.EIGHTBITS,
                parity=serial.PARITY_NONE,
                stopbits=serial.STOPBITS_ONE,
                xonxoff=False,
                rtscts=False,
                dsrdtr=False,
                timeout=0.2,
            )
        except serial.SerialException as exc:
            self._serial = None
            self.error.emit(str(exc))
            return

        self._start_reader()
        self.connected.emit(port)

    def _start_reader(self) -> None:
        self._thread = QThread()
        self._reader = _ReaderWorker(self._serial)
        self._reader.moveToThread(self._thread)
        self._reader.data_received.connect(self.data_received)
        self._reader.error.connect(self._on_reader_error)
        self._thread.started.connect(self._reader.run)
        self._thread.start()

    def pause_reading(self) -> None:
        """Stop our own background read loop without closing the port, so
        an external process (sz/rz, for a Zmodem transfer) can read and
        write the device itself without racing us for bytes."""
        if self._reader is not None:
            self._reader.stop()
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(1000)
        self._thread = None
        self._reader = None

    def resume_reading(self) -> None:
        """Restart our background read loop after pause_reading(), e.g.
        once a Zmodem transfer has finished."""
        if not self.is_open or self._reader is not None:
            return
        self._start_reader()

    def close(self) -> None:
        if self._reader is not None:
            self._reader.stop()
        if self._thread is not None:
            self._thread.quit()
            self._thread.wait(1000)
        self._thread = None
        self._reader = None
        if self._serial is not None:
            try:
                self._serial.close()
            except serial.SerialException:
                pass
        self._serial = None
        self.disconnected.emit()

    def send(self, text: str) -> None:
        if not self.is_open or self._serial is None:
            return
        try:
            self._serial.write(text.encode("latin-1", errors="replace"))
        except serial.SerialException as exc:
            self.error.emit(str(exc))

    def _on_reader_error(self, message: str) -> None:
        self.error.emit(message)
        self.close()


class _ReaderWorker(QObject):
    data_received = Signal(bytes)
    error = Signal(str)

    def __init__(self, ser: serial.Serial) -> None:
        super().__init__()
        self._serial = ser
        self._stop = False

    def stop(self) -> None:
        self._stop = True

    def run(self) -> None:
        while not self._stop:
            try:
                chunk = self._serial.read(4096)
            except serial.SerialException as exc:
                self.error.emit(str(exc))
                return
            if chunk:
                self.data_received.emit(chunk)
