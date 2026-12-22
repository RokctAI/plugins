import os
import unittest
from unittest import mock

from cmds import OAUTH, accounts, connect, refresh, status


class ConnectTest(unittest.TestCase):
    def test_stores_tokens(self):
        rec = connect({"access_token": "a", "refresh_token": "r"})
        self.assertEqual(rec["provider"], "gmail")
        self.assertTrue(status(rec)["connected"])

    def test_missing_refresh_rejected(self):
        with self.assertRaises(ValueError):
            connect({"access_token": "a"})

    def test_status_when_empty(self):
        self.assertFalse(status({})["connected"])


class RefreshTest(unittest.TestCase):
    def test_refresh_replaces_access_token(self):
        env = {"GOOGLE_OAUTH_CLIENT_ID": "id", "GOOGLE_OAUTH_CLIENT_SECRET": "sec"}
        fake = mock.Mock(return_value={"access_token": "new", "expires_in": 3600})
        with mock.patch.dict(os.environ, env):
            rec = refresh({"access_token": "old", "refresh_token": "r"}, post=fake)
        self.assertEqual(rec["access_token"], "new")
        self.assertEqual(fake.call_args[0][1]["grant_type"], "refresh_token")

    def test_refresh_requires_platform_keys(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                refresh({"refresh_token": "r"}, post=mock.Mock())


class EndTest(unittest.TestCase):
    def test_names_the_google_account(self):
        asked = []

        def get(url, token):
            asked.append((url.split("?")[0], token))
            return {"emailAddress": "ann@shop.example"}
        self.assertEqual(accounts({"access_token": "a"}, get), ["ann@shop.example"])
        self.assertEqual(asked, [("https://gmail.googleapis.com/gmail/v1/users/me/profile", "a")])
        self.assertEqual(OAUTH["revoke"]["url"], "https://oauth2.googleapis.com/revoke")


if __name__ == "__main__":
    unittest.main()
