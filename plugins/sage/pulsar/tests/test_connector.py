import json
import os
import sys
import unittest
from unittest import mock

# The connector imports pulsar core (sdk_fx_v16, sdk_cmds_v16). CI sets PULSAR_CORE to core/pulsar.
# With PULSAR_CORE set, an import failure is a test failure. Without it (local runs), the tests skip.
_core = os.environ.get("PULSAR_CORE")
if _core:
    if _core not in sys.path:
        sys.path.insert(0, _core)
    import connector as m
else:
    m = None


@unittest.skipIf(m is None, "pulsar core not on PYTHONPATH (set PULSAR_CORE)")
class SageConnector(unittest.TestCase):
    def test_cmds_registered_under_sage_namespace(self):
        for key, *_ in m._CMDS:
            self.assertTrue(key.startswith("api.connectors.sage."), key)

    def test_writes_are_post_only(self):
        methods = {name: meth for name, _, _, meth in m._SAGE_CMDS}
        for w in ("connect", "disconnect", "select_company", "create_customer", "create_invoice"):
            self.assertEqual(methods[w], ("POST",), w)

    def test_no_key_is_friendly(self):
        with mock.patch.dict("os.environ", {"SAGE_ZA_API_KEY": ""}), mock.patch.object(m.fx, "conf", {}):
            with self.assertRaises(m.SageError):
                m.api_key()

    def test_request_shape(self):
        seen = {}

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"TotalResults": 1, "Results": [{"ID": 7, "Name": "Helios"}]}'

        def fake(req, timeout=None):
            seen["url"] = req.full_url
            seen["auth"] = req.get_header("Authorization")
            seen["method"] = req.get_method()
            return Resp()

        with mock.patch.dict("os.environ", {"SAGE_ZA_API_KEY": "{KEY}"}), mock.patch.object(m.fx, "conf", {}), \
                mock.patch("urllib.request.urlopen", fake):
            out = m.call("Customer/Get", "a@b.co", "pw", 42, {"$top": 5})
        self.assertEqual(out["Results"][0]["ID"], 7)
        self.assertTrue(seen["url"].startswith(m.BASE + "Customer/Get?"))
        self.assertIn("apikey=%7BKEY%7D", seen["url"])
        self.assertIn("companyid=42", seen["url"])
        self.assertTrue(seen["auth"].startswith("Basic "))
        self.assertEqual(seen["method"], "GET")

    def test_invoice_body(self):
        lines = json.dumps([{"description": "Water 500ml", "quantity": 24, "unit_price": 8.5, "item_id": 3}])
        b = m.invoice_body(5, lines, date="2026-12-09")
        self.assertEqual(b["CustomerId"], 5)
        self.assertEqual(b["Lines"][0], {"Description": "Water 500ml", "Quantity": 24.0, "UnitPriceExclusive": 8.5,
                                         "SelectionId": 3, "LineType": 0})
        self.assertEqual(b["Date"], "2026-12-09")
        with self.assertRaises(m.SageError):
            m.invoice_body(None, [])

    def test_odata_quotes_escaped(self):
        self.assertEqual(m.odata_text("O'Neil"), "O''Neil")


if __name__ == "__main__":
    unittest.main()
