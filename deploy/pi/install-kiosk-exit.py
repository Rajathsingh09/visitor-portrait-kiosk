"""Install the physical keyboard shortcut for leaving the Raspberry Pi kiosk."""

import os
import tempfile
from pathlib import Path
from xml.dom import minidom


def install_exit_shortcut(config: Path) -> None:
    key = "C-A-q"
    command = "systemctl --user stop custom-katte-kiosk-browser.service"
    config.parent.mkdir(parents=True, exist_ok=True)
    exists = config.exists()
    document = (
        minidom.parse(str(config))
        if exists
        else minidom.parseString("<labwc_config>\n</labwc_config>")
    )
    root = document.documentElement
    keyboards = root.getElementsByTagName("keyboard")
    if keyboards:
        keyboard = keyboards[0]
    else:
        keyboard = document.createElement("keyboard")
        root.appendChild(document.createTextNode("  "))
        root.appendChild(keyboard)
        root.appendChild(document.createTextNode("\n"))
    bindings = keyboard.getElementsByTagName("keybind")
    for binding in bindings:
        if sorted(binding.getAttribute("key").lower().split("-")) == sorted(key.lower().split("-")):
            actions = binding.getElementsByTagName("action")
            if len(actions) == 1 and actions[0].getAttribute("command") == command:
                return
            raise SystemExit(f"{key} is already assigned in {config}.")
    if not bindings and not keyboard.getElementsByTagName("default"):
        keyboard.appendChild(document.createTextNode("\n    "))
        keyboard.appendChild(document.createElement("default"))
    keyboard.appendChild(document.createTextNode("\n    "))
    binding = document.createElement("keybind")
    binding.setAttribute("key", key)
    action = document.createElement("action")
    action.setAttribute("name", "Execute")
    action.setAttribute("command", command)
    binding.appendChild(action)
    keyboard.appendChild(binding)
    keyboard.appendChild(document.createTextNode("\n  "))

    with tempfile.NamedTemporaryFile(dir=config.parent, delete=False) as temp:
        if exists:
            os.fchmod(temp.fileno(), config.stat().st_mode & 0o777)
        temp.write(document.toxml(encoding="UTF-8") + b"\n")
    os.replace(temp.name, config)


if __name__ == "__main__":
    config_home = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    install_exit_shortcut(config_home / "labwc" / "rc.xml")
