import os
import unittest
from unittest import mock

from connector import connect, status


class ConnectTest(unittest.TestCase):
    def test_records_hub_number(self):
        env = {"WHATSAPP_ACCESS_TOKEN": "t", "WHATSAPP_PHONE_NUMBER_ID": "123"}
        with mock.patch.dict(os.environ, env, clear=False):
            rec = connect({})
        self.assertEqual(rec["phone_number_id"], "123")
        self.assertTrue(status(rec)["connected"])

    def test_fails_without_platform_keys(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(ValueError):
                connect({})


if __name__ == "__main__":
    unittest.main()
