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
        kept_under=lambda user: user,
        keeps=lambda store: None,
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

    def test_a_mailbox_is_kept_by_the_shared_rules_name(self):
        """Core decides which name a person's connections are kept under (the platform's administrator has two)."""
        kept = {}
        fx = m.fx
        with mock.patch.object(m.connector_access, "kept_under", lambda user: "kept:" + user), \
                mock.patch.object(fx, "session", types.SimpleNamespace(user="owner@example.test")), \
                mock.patch.object(fx, "set_password", lambda _s, who, field, value: kept.__setitem__((who, field), value)), \
                mock.patch.object(fx, "get_password", lambda _s, who, field, **_k: kept.get((who, field))), \
                mock.patch.object(m, "_imap"), mock.patch.object(m, "_smtp"):
            self.assertEqual(m.connect("a@example.test", "pw")["status"], "connected")
            self.assertEqual({who for who, _ in kept}, {"kept:owner@example.test"})
            self.assertEqual(m.status()["email"], "a@example.test")
            m._remember_unsubscribe("news@example.test", "email")
            self.assertEqual([r["sender"] for r in m.unsubscribed()["unsubscribed"]], ["news@example.test"])
            m.disconnect()
            self.assertEqual(m.status(), {"status": "not_connected"})
            self.assertEqual({who for who, _ in kept}, {"kept:owner@example.test"})


class UnsubscribeGuard(unittest.TestCase):
    """Ray 2026-12-11: organising mail must never unsubscribe; only the owner's own words can."""

    def test_organize_my_inbox_never_unsubscribes_or_opens_the_mailbox(self):
        with mock.patch.object(m, "_need") as need, mock.patch.object(m, "_imap") as imap:
            for words in ("organize my inbox", "clean up my email", "sort my mail", "tidy my inbox", "", None):
                out = m.unsubscribe("7", owner_words=words)
                self.assertEqual(out["status"], "error")
                self.assertIn("did not ask to unsubscribe", out["message"])
            need.assert_not_called()
            imap.assert_not_called()

    def test_explicit_words_count(self):
        for words in ("Unsubscribe me from the gym", "opt out of these", "stop getting their mail"):
            self.assertTrue(m.asks_to_unsubscribe(words), words)

    def test_undo_list_records_lists_and_undoes(self):
        store = {}
        get = lambda doc, user, key, raise_exception=False: store.get((user, key))
        def put(doc, user, key, value):
            store[(user, key)] = value
        with mock.patch.object(m.fx, "get_password", get), mock.patch.object(m.fx, "set_password", put), \
                mock.patch.object(m, "_need", return_value=({}, "pw")):
            m._remember_unsubscribe("News@Shop.co", "one_click")
            m._remember_unsubscribe("news@shop.co", "email")
            rows = m.unsubscribed()["unsubscribed"]
            self.assertEqual([(r["sender"], r["how"]) for r in rows], [("news@shop.co", "email")])
            self.assertEqual(m.undo_unsubscribe("news@shop.co")["status"], "ok")
            self.assertEqual(m.unsubscribed()["unsubscribed"], [])
            self.assertEqual(m.undo_unsubscribe("news@shop.co")["status"], "error")

    def test_unsubscribe_needs_owner_words_param(self):
        params = {name: p for name, _, p, _ in m._EMAIL_CMDS}
        self.assertIn(("owner_words", m._R), params["unsubscribe"])


if __name__ == "__main__":
    unittest.main()
