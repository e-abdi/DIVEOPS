"""Tabbed panel of command buttons, built from the JSON button config."""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QWidget,
)

from .config_loader import ButtonSpec, GroupSpec

COLUMNS = 3


class ButtonPanel(QTabWidget):
    """Emits send_command (auto-send), fill_command (needs editing/Enter),
    send_raw (exact bytes, no carriage return, e.g. Ctrl-C), or run_action
    (an app-level action, e.g. a Zmodem transfer, handled by MainWindow)."""

    send_command = Signal(str)
    fill_command = Signal(str)
    send_raw = Signal(str, str)  # (bytes-as-text, label)
    run_action = Signal(str)  # action name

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
        row = 0
        col = 0
        current_section = None
        for button_spec in group.buttons:
            if button_spec.section != current_section:
                current_section = button_spec.section
                if current_section is not None:
                    if col != 0:
                        row += 1
                        col = 0
                    grid.addWidget(self._build_section_label(current_section), row, 0, 1, COLUMNS)
                    row += 1
            button = self._build_button(button_spec)
            grid.addWidget(button, row, col)
            col += 1
            if col >= COLUMNS:
                col = 0
                row += 1
        grid.setRowStretch(grid.rowCount(), 1)

        content = QWidget()
        content.setLayout(grid)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(content)
        return scroll

    def _build_section_label(self, name: str) -> QLabel:
        label = QLabel(name)
        label.setStyleSheet("font-weight: bold; margin-top: 6px;")
        return label

    def _build_button(self, spec: ButtonSpec) -> QPushButton:
        button = QPushButton(spec.label)
        if spec.action:
            button.setToolTip(f"Runs {spec.action!r}.")
        elif spec.raw:
            button.setToolTip(f"Sends {spec.command!r} immediately, exactly as-is (no Enter added).")
        else:
            button.setToolTip(spec.command if spec.cr else f"{spec.command} (fills input, not sent)")
        if spec.confirm:
            button.setStyleSheet("QPushButton { color: #b00000; font-weight: bold; }")
        button.clicked.connect(lambda: self._on_clicked(spec))
        return button

    def _on_clicked(self, spec: ButtonSpec) -> None:
        if spec.action:
            self.run_action.emit(spec.action)
        elif spec.raw:
            self.send_raw.emit(spec.command, spec.label)
        elif spec.cr:
            self.send_command.emit(spec.command)
        else:
            self.fill_command.emit(spec.command)
