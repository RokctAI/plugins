import time
import unittest

from cmds import OAUTH, connect, oauth_complete, status

SOON = int(time.time()) + 5184000


class ConnectTest(unittest.TestCase):
    def test_keeps_the_key_its_end_and_the_number_only(self):
        rec = connect({"access_token": "a", "person_id": "p1", "expires_at": SOON, "id_token": "x", "name": "Ann",
                       "email": "ann@example.com", "scope": "openid,profile,w_member_social"})
        self.assertEqual(rec, {"provider": "linkedin", "access_token": "a", "person_id": "p1", "expires_at": SOON})

    def test_a_missing_field_is_refused(self):
        for fields in ({"access_token": "a"}, {"person_id": "p1"}, {}):
            with self.assertRaises(ValueError):
                connect(fields)

    def test_without_the_right_to_post_it_is_refused(self):
        with self.assertRaisesRegex(ValueError, "did not allow posting"):
            connect({"access_token": "a", "person_id": "p1", "scope": "openid profile"})
        self.assertTrue(connect({"access_token": "a", "person_id": "p1", "scope": "openid w_member_social"}))


class SignInTest(unittest.TestCase):
    def test_asks_for_posting_and_the_name_and_nothing_else(self):
        self.assertEqual(OAUTH["scopes"], ["openid", "profile", "w_member_social"])
        self.assertTrue(OAUTH["authorize_url"].startswith("https://www.linkedin.com/"))
        self.assertTrue(OAUTH["token_url"].startswith("https://www.linkedin.com/"))

    def test_asks_linkedin_whose_profile_it_is(self):
        seen = []

        def get(url, token):
            seen.append((url, token))
            return {"sub": "p1", "name": "Ann"}

        self.assertEqual(oauth_complete({"access_token": "a"}, {"person_id": "p2"}, get=get),
                         {"access_token": "a", "person_id": "p1"})
        self.assertEqual(seen, [("https://api.linkedin.com/v2/userinfo", "a")])

    def test_no_number_is_a_clear_error(self):
        for answer in ({}, None, []):
            with self.assertRaises(ValueError):
                oauth_complete({"access_token": "a"}, {}, get=lambda url, tok: answer)


class StatusTest(unittest.TestCase):
    def test_connected_until_the_key_ends(self):
        rec = {"access_token": "a", "person_id": "p1", "expires_at": SOON}
        self.assertEqual(status(rec), {"connected": True, "expires_at": SOON})
        self.assertEqual(status({**rec, "expires_at": int(time.time()) - 1}), {"connected": False})

    def test_nothing_kept_is_not_connected(self):
        for rec in (None, {}, {"person_id": "p1"}):
            self.assertEqual(status(rec), {"connected": False})


if __name__ == "__main__":
    unittest.main()
