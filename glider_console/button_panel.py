"""Tabbed panel of command buttons, built from the JSON button config."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QWidget,
)

from .config_loader import ButtonSpec, GroupSpec

COLUMNS = 3


class ButtonPanel(QTabWidget):
    """Emits send_command (auto-send), fill_command (needs editing/Enter),
    or send_raw (exact bytes, no carriage return, e.g. Ctrl-C)."""

    send_command = Signal(str)
    fill_command = Signal(str)
    send_raw = Signal(str, str)  # (bytes-as-text, label)

    def __init__(self) -> None:
        super().__init__()
        self.setDocumentMode(True)

    def set_groups(self, groups: list[GroupSpec]) -> None:
        while self.count():
            self.removeTab(0)
        for group in groups:
            self.addTab(self._build_group_tab(group), group.name)

    def _build_group_tab(self, group: GroupSpec) -> QWidget:
        grid = QGridLayout()
        grid.setSpacing(4)
        for index, button_spec in enumerate(group.buttons):
            button = self._build_button(button_spec)
            grid.addWidget(button, index // COLUMNS, index % COLUMNS)
        grid.setRowStretch(grid.rowCount(), 1)

        content = QWidget()
        content.setLayout(grid)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        return scroll

    def _build_button(self, spec: ButtonSpec) -> QPushButton:
        button = QPushButton(spec.label)
        if spec.raw:
            button.setToolTip(f"Sends {spec.command!r} immediately, exactly as-is (no Enter added).")
        else:
            button.setToolTip(spec.command if spec.cr else f"{spec.command} (fills input, not sent)")
        if spec.confirm:
            button.setStyleSheet("QPushButton { color: #b00000; font-weight: bold; }")
        button.clicked.connect(lambda: self._on_clicked(spec))
        return button

    def _on_clicked(self, spec: ButtonSpec) -> None:
        if spec.raw:
            self.send_raw.emit(spec.command, spec.label)
        elif spec.cr:
            self.send_command.emit(spec.command)
        else:
            self.fill_command.emit(spec.command)
