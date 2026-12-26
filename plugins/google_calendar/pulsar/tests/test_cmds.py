import os
import unittest
from unittest import mock

from cmds import OAUTH, accounts, connect, day, refresh, status


class ConnectTest(unittest.TestCase):
    def test_stores_tokens(self):
        rec = connect({"access_token": "a", "refresh_token": "r"})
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
        self.assertEqual(rec["refresh_token"], "r")
        self.assertEqual(fake.call_args[0][1]["grant_type"], "refresh_token")

    def test_refresh_requires_platform_keys(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                refresh({"refresh_token": "r"}, post=mock.Mock())


class DayTest(unittest.TestCase):
    def test_reads_what_has_a_time_and_was_not_declined(self):
        def at(start, end, **more):
            return dict({"summary": "Haircut", "start": {"dateTime": start}, "end": {"dateTime": end}}, **more)
        asked = []

        def get(url, token):
            asked.append((url, token))
            return {"items": [
                at("2026-12-28T10:00:00+02:00", "2026-12-28T10:30:00+02:00"),
                {"summary": "Public holiday", "start": {"date": "2026-12-28"}, "end": {"date": "2026-12-29"}},
                at("2026-12-28T11:00:00Z", "2026-12-28T12:00:00Z", status="cancelled"),
                at("2026-12-28T12:00:00Z", "2026-12-28T13:00:00Z", attendees=[{"self": True, "responseStatus": "declined"}]),
                at("2026-12-28T13:00:00Z", "2026-12-28T14:00:00Z", summary=None, attendees=[{"responseStatus": "declined"}]),
            ]}
        found = day({"access_token": "a"}, "2026-12-28T00:00:00+00:00", "2026-12-29T00:00:00+00:00", get)
        self.assertEqual(found, [{"at": "2026-12-28T10:00:00+02:00", "until": "2026-12-28T10:30:00+02:00", "title": "Haircut"},
                                 {"at": "2026-12-28T13:00:00Z", "until": "2026-12-28T14:00:00Z", "title": ""}])
        url, token = asked[0]
        self.assertEqual(token, "a")
        self.assertIn("timeMin=2026-12-28T00%3A00%3A00%2B00%3A00", url)
        self.assertIn("singleEvents=true", url)

    def test_an_empty_day(self):
        self.assertEqual(day({"access_token": "a"}, "x", "y", lambda url, token: {}), [])


class EndTest(unittest.TestCase):
    def test_names_the_google_account(self):
        asked = []

        def get(url, token):
            asked.append((url.split("?")[0], token))
            return {"id": "ann@shop.example"}
        self.assertEqual(accounts({"access_token": "a"}, get), ["ann@shop.example"])
        self.assertEqual(asked, [("https://www.googleapis.com/calendar/v3/calendars/primary", "a")])
        self.assertEqual(OAUTH["revoke"]["url"], "https://oauth2.googleapis.com/revoke")


if __name__ == "__main__":
    unittest.main()
