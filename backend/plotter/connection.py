"""USB detection shared by the kiosk and NextDraw worker."""

import os

from serial.tools import list_ports


PLOTTER_REQUIRED = "Connect the pen plotter. Image generation requires a connected plotter."


def connected_port():
    """Return the port for one identifiable NextDraw without opening it."""
    try:
        ports = [port.device for port in list_ports.comports()
                 if (port.vid, port.pid) == (0x04D8, 0xFD92)]
    except OSError:
        return None
    requested = os.environ.get("KIOSK_PLOTTER_PORT")
    if requested:
        target = os.path.normcase(os.path.realpath(requested))
        ports = [port for port in ports if os.path.normcase(os.path.realpath(port)) == target]
    return ports[0] if len(ports) == 1 else None
