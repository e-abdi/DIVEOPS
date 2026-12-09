"""Loads and validates the button-layout config (groups of command buttons)."""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

DEFAULT_CONFIG_PATH = Path(__file__).parent / "config" / "buttons.json"


@dataclass
class ButtonSpec:
    label: str
    command: str = ""
    cr: bool = True
    confirm: bool = False
    raw: bool = False
    section: str | None = None
    # Set instead of 'command' for a button that triggers app-level behavior
    # (e.g. a Zmodem transfer) rather than sending text over the serial link.
    action: str | None = None


@dataclass
class GroupSpec:
    name: str
    buttons: list[ButtonSpec]


class ConfigError(Exception):
    pass


def load_buttons(path: Path = DEFAULT_CONFIG_PATH) -> list[GroupSpec]:
    try:
        raw = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"Could not read button config {path}: {exc}") from exc

    groups_raw = raw.get("groups")
    if not isinstance(groups_raw, list):
        raise ConfigError("Button config must have a top-level 'groups' list.")

    groups: list[GroupSpec] = []
    for group_index, group_raw in enumerate(groups_raw):
        if not isinstance(group_raw, dict) or "name" not in group_raw or "buttons" not in group_raw:
            raise ConfigError(f"Group #{group_index} must have 'name' and 'buttons'.")
        if not group_raw.get("enabled", True):
            continue  # commented out: keep it in the file, just don't show the tab
        buttons: list[ButtonSpec] = []
        for button_index, button_raw in enumerate(group_raw["buttons"]):
            try:
                label = button_raw["label"]
                action = button_raw.get("action")
                if action is None and "command" not in button_raw:
                    raise ConfigError(
                        f"Group '{group_raw['name']}' button #{button_index} needs "
                        "'command' or 'action'."
                    )
                buttons.append(
                    ButtonSpec(
                        label=label,
                        command=button_raw.get("command", ""),
                        cr=bool(button_raw.get("cr", True)),
                        confirm=bool(button_raw.get("confirm", False)),
                        raw=bool(button_raw.get("raw", False)),
                        section=button_raw.get("section"),
                        action=action,
                    )
                )
            except KeyError as exc:
                raise ConfigError(
                    f"Group '{group_raw['name']}' button #{button_index} is missing {exc}."
                ) from exc
        groups.append(GroupSpec(name=group_raw["name"], buttons=buttons))
    return groups
