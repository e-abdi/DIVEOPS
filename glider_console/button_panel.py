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
    """Emits send_command (auto-send) or fill_command (needs editing/Enter)."""

    send_command = Signal(str)
    fill_command = Signal(str)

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
        button.setToolTip(spec.command if spec.cr else f"{spec.command} (fills input, not sent)")
        if spec.confirm:
            button.setStyleSheet("QPushButton { color: #b00000; font-weight: bold; }")
        button.clicked.connect(lambda: self._on_clicked(spec))
        return button

    def _on_clicked(self, spec: ButtonSpec) -> None:
        if spec.cr:
            self.send_command.emit(spec.command)
        else:
            self.fill_command.emit(spec.command)
