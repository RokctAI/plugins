import json
import sys
import types
import unittest
from unittest import mock


def _stub(name, **attrs):
    """Register a stand-in module so the connector's core imports resolve without the Pulsar gateway."""
    mod = types.ModuleType(name)
    mod.__dict__.update(attrs)
    sys.modules[name] = mod
    return mod


# connector.py imports core Pulsar modules. Importing the real ones pulls in the whole gateway and SDK
# packages from other repos (pulsar_map, zones). These tests exercise the connector's own logic only.
_pulsar = _stub("pulsar")
for _name, _attrs in (
    ("sdk_fx_v16", dict(
        conf={},
        session=types.SimpleNamespace(user="Guest"),
        db=types.SimpleNamespace(commit=lambda: None),
        get_password=lambda *a, **k: None,
        set_password=lambda *a, **k: None,
        log_error=lambda *a, **k: None,
        get_traceback=lambda: "",
    )),
    ("sdk_cmds_v16", dict(fn=lambda *a, **k: None)),
    ("connector_access", dict(
        mailbox_owner=lambda error_cls: "owner@example.test",
        stick_requester=lambda user: None,
        kept_under=lambda user: user,
        keeps=lambda store: None,
    )),
):
    setattr(_pulsar, _name, _stub("pulsar." + _name, **_attrs))

import cmds as m  # noqa: E402


class SageConnector(unittest.TestCase):
    def test_cmds_registered_under_sage_namespace(self):
        for key, *_ in m._CMDS:
            self.assertTrue(key.startswith("api.connectors.sage."), key)

    def test_writes_are_post_only(self):
        methods = {name: meth for name, _, _, meth in m._SAGE_CMDS}
        for w in ("connect", "disconnect", "select_company", "create_customer", "create_invoice"):
            self.assertEqual(methods[w], ("POST",), w)

    def test_a_login_is_kept_by_the_shared_rules_name(self):
        """Core decides which name a person's connections are kept under (the platform's administrator has two)."""
        kept = {}
        with mock.patch.object(m.connector_access, "kept_under", lambda user: "kept:" + user), \
                mock.patch.object(m.fx, "session", types.SimpleNamespace(user="owner@example.test")), \
                mock.patch.object(m.fx, "set_password", lambda _s, who, field, value: kept.__setitem__((who, field), value)), \
                mock.patch.object(m.fx, "get_password", lambda _s, who, field, **_k: kept.get((who, field))), \
                mock.patch.object(m, "_companies", lambda u, p: [{"id": 1, "name": "A"}]):
            self.assertEqual(m.connect("a@example.test", "pw")["status"], "connected")
            self.assertEqual(m.status()["username"], "a@example.test")
            self.assertEqual(m.select_company(1)["status"], "connected")
            m.disconnect()
            self.assertEqual(m.status(), {"status": "not_connected"})
            self.assertEqual({who for who, _ in kept}, {"kept:owner@example.test"})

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
