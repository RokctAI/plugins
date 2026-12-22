import os
import unittest
from unittest import mock

from cmds import accounts, connect, refresh, status


class ConnectTest(unittest.TestCase):
    def test_stores_realm(self):
        rec = connect({"access_token": "a", "refresh_token": "r", "realm_id": "9130"})
        self.assertEqual(rec["realm_id"], "9130")
        self.assertTrue(status(rec)["connected"])

    def test_missing_realm_rejected(self):
        with self.assertRaises(ValueError):
            connect({"access_token": "a", "refresh_token": "r"})


class RefreshTest(unittest.TestCase):
    def test_refresh_sends_basic_auth_and_replaces_token(self):
        env = {"QBO_CLIENT_ID": "id", "QBO_CLIENT_SECRET": "sec"}
        fake = mock.Mock(return_value={"access_token": "new", "refresh_token": "r2", "expires_in": 3600})
        with mock.patch.dict(os.environ, env):
            rec = refresh({"access_token": "old", "refresh_token": "r", "realm_id": "9130"}, post=fake)
        self.assertEqual(rec["access_token"], "new")
        self.assertEqual(rec["refresh_token"], "r2")
        self.assertEqual(rec["realm_id"], "9130")
        headers = fake.call_args[0][2]
        self.assertTrue(headers["Authorization"].startswith("Basic "))

    def test_refresh_requires_platform_keys(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                refresh({"refresh_token": "r", "realm_id": "1"}, post=mock.Mock())


class EndTest(unittest.TestCase):
    def test_names_the_company(self):
        self.assertEqual(accounts({"realm_id": "123"}, None), ["123"])


if __name__ == "__main__":
    unittest.main()


class OAuthCompleteTest(unittest.TestCase):
    def test_realm_comes_from_the_return_address(self):
        from cmds import OAUTH, connect, oauth_complete
        out = oauth_complete({"access_token": "a", "refresh_token": "r"}, {"realmId": "4620"})
        self.assertEqual(connect(out)["realm_id"], "4620")
        self.assertEqual(OAUTH["token_auth"], "basic")
