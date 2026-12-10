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


_pulsar = _stub("pulsar")
for _name, _attrs in (
    ("sdk_fx_v16", dict(
        conf={},
        session=types.SimpleNamespace(user="Guest"),
        db=types.SimpleNamespace(commit=lambda: None),
        request=types.SimpleNamespace(environ={}),
        get_password=lambda *a, **k: None,
        set_password=lambda *a, **k: None,
        log_error=lambda *a, **k: None,
        get_traceback=lambda: "",
    )),
    ("sdk_cmds_v16", dict(fn=lambda *a, **k: None)),
    ("connector_access", dict(
        mailbox_owner=lambda error_cls: "owner@example.test",
        stick_requester=lambda user: None,
    )),
):
    setattr(_pulsar, _name, _stub("pulsar." + _name, **_attrs))

import cmds as m  # noqa: E402


class EmailConnector(unittest.TestCase):
    def test_cmds_registered_under_email_namespace(self):
        for key, *_ in m._CMDS:
            self.assertTrue(key.startswith("api.connectors.email."), key)

    def test_writes_are_post_only(self):
        methods = {name: meth for name, _, _, meth in m._EMAIL_CMDS}
        for w in ("connect", "disconnect", "unsubscribe", "move", "send"):
            self.assertEqual(methods[w], ("POST",), w)

    def test_mailbox_owner_uses_shared_rule(self):
        self.assertEqual(m._mailbox_owner(), "owner@example.test")

    def test_stick_requester_uses_shared_rule(self):
        self.assertIsNone(m._stick_requester("ray@juvo.app"))


if __name__ == "__main__":
    unittest.main()
