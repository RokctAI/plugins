import base64
import json
import os
import unittest
from unittest import mock

from cmds import accounts, connect, refresh, status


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


class EndTest(unittest.TestCase):
    def test_names_the_login_and_the_organisation(self):
        claims = base64.urlsafe_b64encode(json.dumps({"xero_userid": "u1"}).encode()).decode().rstrip("=")
        self.assertEqual(accounts({"id_token": "h.%s.s" % claims, "tenant_id": "t1"}, None),
                         ["login:u1", "organisation:t1"])

    def test_without_a_new_sign_in_nobody_is_named(self):
        with self.assertRaises(KeyError):
            accounts({"tenant_id": "t1"}, None)


if __name__ == "__main__":
    unittest.main()


class OAuthCompleteTest(unittest.TestCase):
    def test_takes_the_newest_organisation(self):
        from cmds import OAUTH, oauth_complete
        rows = [{"tenantId": "old", "tenantType": "ORGANISATION", "createdDateUtc": "2026-01-01T00:00:00"},
                {"tenantId": "new", "tenantType": "ORGANISATION", "createdDateUtc": "2026-12-12T00:00:00"},
                {"tenantId": "p", "tenantType": "PRACTICE", "createdDateUtc": "2026-12-13T00:00:00"}]
        out = oauth_complete({"access_token": "a", "refresh_token": "r"}, {}, get=lambda url, tok: rows)
        self.assertEqual(out["tenant_id"], "new")
        self.assertEqual(OAUTH["token_auth"], "basic")

    def test_no_organisation_is_a_clear_error(self):
        from cmds import oauth_complete
        with self.assertRaises(ValueError):
            oauth_complete({"access_token": "a"}, {}, get=lambda url, tok: [])
