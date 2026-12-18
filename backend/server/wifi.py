"""Local Wi-Fi control through the Raspberry Pi's NetworkManager system bus."""

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
import os
import sys
import uuid


NM = "org.freedesktop.NetworkManager"
ROOT = "/org/freedesktop/NetworkManager"
DEVICE = NM + ".Device"
WIRELESS = DEVICE + ".Wireless"
AP = NM + ".AccessPoint"
ACTIVE = NM + ".Connection.Active"
PROFILE = NM + ".Settings.Connection"
PROPERTIES = "org.freedesktop.DBus.Properties"

MESSAGES = {
    "unavailable": "Wi-Fi control is unavailable. Check NetworkManager and the kiosk user's permissions.",
    "scan_failed": "The kiosk could not scan for Wi-Fi. Check that Wi-Fi is enabled and try again.",
    "not_found": "That network is out of range. Scan again or pick another network.",
    "wrong_password": "That password did not work. Check it and try again.",
    "connection_failed": "The kiosk could not join that network. Check the network and try again.",
    "timeout": "The Wi-Fi connection timed out. Check the signal and try again.",
}


class WifiError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(MESSAGES[code])


class BusError(Exception):
    pass


def wifi_mode():
    if sys.platform == "linux" and os.environ.get("KIOSK_WIFI_MODE", "networkmanager") == "networkmanager":
        return "networkmanager"
    return "simulation"


@dataclass(frozen=True)
class AccessPoint:
    path: str
    ssid: bytes
    signal: int
    security: str | None

    @property
    def name(self):
        return self.ssid.decode("utf-8", errors="replace")


def security_mode(properties):
    flags = properties["WpaFlags"] | properties["RsnFlags"]
    if flags & 0x100:
        return "wpa-psk"
    if flags & 0x400:
        return "sae"
    if not flags and not properties["Flags"] & 1:
        return "open"
    return None


class NetworkManager:
    def __init__(self, bus, message, error_type, variant):
        self.bus = bus
        self.message = message
        self.error_type = error_type
        self.variant = variant
        self.device = "/"

    async def call(self, path, interface, member, signature="", *args):
        reply = await asyncio.wait_for(self.bus.call(self.message(destination=NM, path=path, interface=interface,
                                                                 member=member, signature=signature, body=list(args))), 6)
        if reply.message_type == self.error_type:
            # D-Bus error bodies can contain request details. Keep only the error name.
            raise BusError(reply.error_name)
        return reply.body

    async def read(self, path, interface, name):
        [value] = await self.call(path, PROPERTIES, "Get", "ss", interface, name)
        return value.value

    async def access_point(self, path):
        [values] = await self.call(path, PROPERTIES, "GetAll", "s", AP)
        properties = {key: value.value for key, value in values.items()}
        return AccessPoint(path, bytes(properties["Ssid"]), properties["Strength"], security_mode(properties))

    async def status(self):
        path = await self.read(self.device, WIRELESS, "ActiveAccessPoint")
        if path == "/" or await self.read(self.device, DEVICE, "State") != 100:
            return dict(connected=False, ssid=None, signal=None, address=None)
        current = await self.access_point(path)
        ip_config = await self.read(self.device, DEVICE, "Ip4Config")
        addresses = await self.read(ip_config, NM + ".IP4Config", "AddressData") if ip_config != "/" else []
        address = next((item["address"].value for item in addresses if "address" in item), None)
        return dict(connected=True, ssid=current.name, signal=current.signal, address=address)

    async def scan(self):
        last = await self.read(self.device, WIRELESS, "LastScan")
        try:
            await self.call(self.device, WIRELESS, "RequestScan", "a{sv}", {})
        except BusError:
            # Recent or in-progress scans are rate limited by NetworkManager.
            if last < 0:
                raise WifiError("scan_failed") from None
        else:
            for _ in range(12):
                await asyncio.sleep(.35)
                if await self.read(self.device, WIRELESS, "LastScan") != last:
                    break
        current = await self.read(self.device, WIRELESS, "ActiveAccessPoint")
        points = await self.visible_points()
        selected = {}
        for point in sorted(points, key=lambda item: (item.path != current, -item.signal)):
            selected.setdefault(point.name, point)
        return [dict(ssid=point.name, signal=point.signal, secure=point.security != "open", current=point.path == current)
                for point in selected.values()]

    async def visible_points(self):
        paths = await self.read(self.device, WIRELESS, "AccessPoints")
        points = []
        for path in paths:
            try:
                point = await self.access_point(path)
            except BusError as error:
                if str(error) != "org.freedesktop.DBus.Error.UnknownObject":
                    raise
                continue
            if point.ssid and point.security:
                points.append(point)
        return points

    def settings(self, point, password):
        variant = self.variant
        config = {
            "connection": {"id": variant("s", f"Custom Katte · {point.name}"),
                           "uuid": variant("s", str(uuid.uuid4())),
                           "type": variant("s", "802-11-wireless"),
                           "autoconnect": variant("b", True)},
            "802-11-wireless": {"ssid": variant("ay", point.ssid), "mode": variant("s", "infrastructure")},
            "ipv4": {"method": variant("s", "auto")},
            "ipv6": {"method": variant("s", "auto")},
        }
        if point.security != "open":
            config["802-11-wireless-security"] = {"key-mgmt": variant("s", point.security),
                                                  "psk": variant("s", password)}
        return config

    async def connect(self, name, password):
        points = [point for point in await self.visible_points()
                  if point.name == name and (point.security != "open") == bool(password)]
        if not points:
            raise WifiError("not_found")
        point = max(points, key=lambda item: item.signal)
        if point.security != "open" and not 8 <= len(password) <= 63:
            raise WifiError("wrong_password")
        # Roll back only to a connection that was working when the switch began. A profile that was already
        # failing or retrying (a phone hotspot that went away) is left to NetworkManager's autoconnect,
        # instead of being forced back on and leaving the kiosk with no Wi-Fi.
        active_before = await self.read(self.device, DEVICE, "ActiveConnection")
        working = active_before != "/" and await self.read(self.device, DEVICE, "State") == 100
        previous = await self.read(active_before, ACTIVE, "Connection") if working else "/"
        profile = None
        try:
            profile, active, _ = await self.call(ROOT, NM, "AddAndActivateConnection2", "a{sa{sv}}ooa{sv}",
                                                 self.settings(point, password), self.device, point.path,
                                                 {"persist": self.variant("s", "volatile")})
            status = await asyncio.wait_for(self.wait_until_connected(active, point), 38)
            await self.call(profile, PROFILE, "Save")
            return status
        except (BusError, WifiError, TimeoutError) as error:
            if profile:
                try:
                    await self.call(profile, PROFILE, "Delete")
                except (BusError, TimeoutError):
                    pass
            if previous != "/":
                try:
                    await self.call(ROOT, NM, "ActivateConnection", "ooo", previous, self.device, "/")
                except (BusError, TimeoutError):
                    pass
            if isinstance(error, TimeoutError):
                raise WifiError("timeout") from None
            if isinstance(error, BusError):
                raise WifiError("connection_failed") from None
            raise

    async def wait_until_connected(self, active, point):
        while True:
            try:
                state = await self.read(active, ACTIVE, "State")
            except BusError:
                state = 4
            if state == 2:
                status = await self.status()
                if status["connected"] and status["ssid"] == point.name:
                    return status
            if state == 4:
                _, reason = await self.read(self.device, DEVICE, "StateReason")
                raise WifiError("wrong_password" if reason == 7 else "connection_failed")
            await asyncio.sleep(.45)


@asynccontextmanager
async def open_manager():
    if wifi_mode() != "networkmanager":
        raise WifiError("unavailable")
    try:
        from dbus_next import BusType, Message, MessageType, Variant
        from dbus_next.aio import MessageBus

        bus = await asyncio.wait_for(MessageBus(bus_type=BusType.SYSTEM).connect(), 4)
    except (ImportError, OSError, TimeoutError):
        raise WifiError("unavailable") from None
    try:
        manager = NetworkManager(bus, Message, MessageType.ERROR, Variant)
        [manager.device] = await manager.call(ROOT, NM, "GetDeviceByIpIface", "s",
                                              os.environ.get("KIOSK_WIFI_INTERFACE", "wlan0"))
        yield manager
    except (BusError, TimeoutError, OSError):
        raise WifiError("unavailable") from None
    finally:
        bus.disconnect()
