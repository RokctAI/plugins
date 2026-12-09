import unittest

from connector import connect, status


class ConnectTest(unittest.TestCase):
    def test_stores_bot_token(self):
        rec = connect({"bot_token": "xoxb-1", "team_id": "T1"})
        self.assertTrue(status(rec)["connected"])

    def test_rejects_non_bot_token(self):
        with self.assertRaises(ValueError):
            connect({"bot_token": "xoxp-1", "team_id": "T1"})


if __name__ == "__main__":
    unittest.main()
