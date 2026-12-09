import os
import unittest
from unittest import mock

from connector import connect, refresh, status


class ConnectTest(unittest.TestCase):
    def test_stores_tokens(self):
        rec = connect({"access_token": "a", "refresh_token": "r"})
        self.assertEqual(rec["access_token"], "a")
        self.assertTrue(status(rec)["connected"])

    def test_missing_tokens_rejected(self):
        with self.assertRaises(ValueError):
            connect({"access_token": "a"})

    def test_status_when_empty(self):
        self.assertFalse(status({})["connected"])


class RefreshTest(unittest.TestCase):
    def test_refresh_replaces_access_token(self):
        env = {"MS_GRAPH_CLIENT_ID": "id", "MS_GRAPH_CLIENT_SECRET": "sec"}
        fake = mock.Mock(return_value={"access_token": "new", "expires_in": 60})
        with mock.patch.dict(os.environ, env):
            rec = refresh({"access_token": "old", "refresh_token": "r"}, post=fake)
        self.assertEqual(rec["access_token"], "new")
        self.assertEqual(rec["refresh_token"], "r")
        self.assertIsNotNone(rec["expires_at"])
        sent = fake.call_args[0][1]
        self.assertEqual(sent["grant_type"], "refresh_token")

    def test_refresh_requires_platform_keys(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                refresh({"refresh_token": "r"}, post=mock.Mock())


if __name__ == "__main__":
    unittest.main()
