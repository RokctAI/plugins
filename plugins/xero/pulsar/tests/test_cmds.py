import os
import unittest
from unittest import mock

from cmds import connect, refresh, status


class ConnectTest(unittest.TestCase):
    def test_stores_tenant(self):
        rec = connect({"access_token": "a", "refresh_token": "r", "tenant_id": "t1"})
        self.assertEqual(rec["tenant_id"], "t1")
        self.assertTrue(status(rec)["connected"])

    def test_missing_tenant_rejected(self):
        with self.assertRaises(ValueError):
            connect({"access_token": "a", "refresh_token": "r"})


class RefreshTest(unittest.TestCase):
    def test_refresh_sends_basic_auth_and_keeps_tenant(self):
        env = {"XERO_CLIENT_ID": "id", "XERO_CLIENT_SECRET": "sec"}
        fake = mock.Mock(return_value={"access_token": "new", "refresh_token": "r2", "expires_in": 1800})
        with mock.patch.dict(os.environ, env):
            rec = refresh({"access_token": "old", "refresh_token": "r", "tenant_id": "t1"}, post=fake)
        self.assertEqual(rec["access_token"], "new")
        self.assertEqual(rec["refresh_token"], "r2")
        self.assertEqual(rec["tenant_id"], "t1")
        self.assertTrue(fake.call_args[0][2]["Authorization"].startswith("Basic "))

    def test_refresh_requires_platform_keys(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                refresh({"refresh_token": "r", "tenant_id": "t1"}, post=mock.Mock())


if __name__ == "__main__":
    unittest.main()
