"""NetworkManager control and access tests using local fixtures."""
import tempfile
import unittest
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException, Request

from backend.server import api
from backend.server.wifi import ACTIVE, DEVICE, NM, PROFILE, ROOT, AccessPoint, NetworkManager, WifiError
from backend.server.workflow import Workflow


class NetworkManagerTests(unittest.IsolatedAsyncioTestCase):
    def manager(self):
        manager = NetworkManager(None, None, None, lambda signature, value: value)
        manager.device = "/device"
        manager.visible_points = AsyncMock(return_value=[AccessPoint("/ap", b"Venue", 84, "wpa-psk")])
        manager.read = AsyncMock(side_effect=["/old-active", 100, "/old-profile"])
        manager.call = AsyncMock(side_effect=[["/new-profile", "/new-active", {}], [], []])
        return manager

    async def test_connect_only_saves_profile_after_activation(self):
        manager = self.manager()
        manager.wait_until_connected = AsyncMock(return_value={"connected": True, "ssid": "Venue"})
        result = await manager.connect("Venue", "demo-passphrase")
        self.assertTrue(result["connected"])
        configure, save = manager.call.await_args_list
        self.assertEqual(configure.args[:4], (ROOT, NM, "AddAndActivateConnection2", "a{sa{sv}}ooa{sv}"))
        self.assertEqual(configure.args[4]["802-11-wireless-security"]["psk"], "demo-passphrase")
        self.assertEqual(configure.args[7], {"persist": "volatile"})
        manager.wait_until_connected.assert_awaited_once()
        self.assertEqual(save.args, ("/new-profile", PROFILE, "Save"))

    async def test_failed_activation_removes_profile_and_reactivates_previous_network(self):
        manager = self.manager()
        manager.wait_until_connected = AsyncMock(side_effect=WifiError("wrong_password"))
        with self.assertRaises(WifiError) as refused:
            await manager.connect("Venue", "invalid-password")
        self.assertEqual(refused.exception.code, "wrong_password")
        self.assertEqual(manager.call.await_args_list[1].args, ("/new-profile", PROFILE, "Delete"))
        self.assertEqual(manager.call.await_args_list[2].args,
                         (ROOT, NM, "ActivateConnection", "ooo", "/old-profile", "/device", "/"))
        self.assertEqual(manager.read.await_args_list[0].args, ("/device", DEVICE, "ActiveConnection"))
        self.assertEqual(manager.read.await_args_list[1].args, ("/device", DEVICE, "State"))
        self.assertEqual(manager.read.await_args_list[2].args, ("/old-active", ACTIVE, "Connection"))

    async def test_failed_switch_does_not_force_back_a_network_that_was_already_failing(self):
        # Seen on the Pi on 18 Dec 2026: a hotspot dropped, NetworkManager was retrying it (device state 50,
        # config), the operator tried another join, and the rollback forced the dead hotspot back on.
        manager = self.manager()
        manager.read = AsyncMock(side_effect=["/retrying-active", 50])
        manager.call = AsyncMock(side_effect=[["/new-profile", "/new-active", {}], []])
        manager.wait_until_connected = AsyncMock(side_effect=WifiError("connection_failed"))
        with self.assertRaises(WifiError):
            await manager.connect("Venue", "demo-passphrase")
        self.assertEqual(manager.call.await_args_list[1].args, ("/new-profile", PROFILE, "Delete"))
        self.assertEqual(len(manager.call.await_args_list), 2)  # no ActivateConnection of the failing profile
        self.assertEqual(manager.read.await_count, 2)  # never read the failing profile as a rollback target


class WifiEndpointTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        env = {"KIOSK_DATA_DIR": directory.name, "KIOSK_GENERATION": "demo", "KIOSK_PLOTTING": "simulate",
               "KIOSK_WEB_PORT": "8800", "KIOSK_API_PORT": "8801"}
        config = patch.dict("os.environ", env)
        config.start()
        self.addCleanup(config.stop)
        self.workflow = Workflow()
        self.workflow.store.initialize()
        self.manager = SimpleNamespace(connect=AsyncMock(return_value={"connected": True, "ssid": "Venue"}))

        @asynccontextmanager
        async def open_fixture():
            yield self.manager

        app = patch.multiple(api, service=self.workflow, open_manager=open_fixture)
        app.start()
        self.addCleanup(app.stop)
        self.credentials = api.WifiJoin(ssid="Venue", password="fixture-password")

    def request(self, **headers):
        values = {"host": "127.0.0.1:8801", **headers}
        return Request({"type": "http", "method": "POST", "client": ("127.0.0.1", 1234),
                        "headers": [(key.encode(), value.encode()) for key, value in values.items()]})

    async def test_wifi_credentials_are_only_accepted_from_local_kiosk_origin(self):
        for headers in ({}, {"origin": "https://visitor.example"}, {"origin": "http://127.0.0.1:8800", "host": "outside.invalid"}):
            with self.subTest(headers=headers):
                with self.assertRaises(HTTPException) as denied:
                    await api.wireless_connect(self.request(**headers), self.credentials)
                self.assertEqual(denied.exception.status_code, 403)
        self.manager.connect.assert_not_awaited()
        result = await api.wireless_connect(self.request(origin="http://127.0.0.1:8800"), self.credentials)
        self.assertEqual(result, {"connected": True, "ssid": "Venue"})
        self.assertFalse(self.workflow.wifi_switching)

    async def test_existing_job_prevents_network_switch(self):
        self.workflow.store.add("busy", {"generation": "demo"}, "fixture", lambda: None)
        with self.assertRaises(HTTPException) as busy:
            await api.wireless_connect(self.request(origin="http://127.0.0.1:8800"), self.credentials)
        self.assertEqual(busy.exception.status_code, 409)
        self.manager.connect.assert_not_awaited()
