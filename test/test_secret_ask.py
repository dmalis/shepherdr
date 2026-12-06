"""One secret ask per name per machine (#1114): `shepherdr-secret ask NAME` joins another agent's open ask of the same
name on this machine (one box, one answer for all; service/secrets.ts Secrets.box), says so when the secret is already
kept where the agent reaches it, and a cancel withdraws only the canceller's own ask. herdr-core is a recorder here."""
import home_guard  # noqa: F401  (first: every test on a throwaway home, never the real one)
import importlib.machinery
import importlib.util
import io
import os
import sys
import types
import unittest
from contextlib import redirect_stdout
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


secret = load("shepherdr_secret_ask_under_test", os.path.join(ROOT, "bin", "shepherdr-secret"))
NAME = "CLOUDFLARE_API_TOKEN"
ASK = f"shepherdr.secret.ask.{NAME}"


class Ask(unittest.TestCase):
    """This agent is t4 in space spB; terminals: {address: labels} on this machine's core."""

    def world(self, terminals, me_labels=None, vault=()):
        self.labelled = []

        def hc_json(*args, session=None):
            if args == ("ls",):
                return {"terminals": [{"address": a, "state": "live", "name": f"agent {a}"} for a in terminals]}
            if args[0] == "get":
                return {"labels": terminals.get(args[1], {})}
            return None

        def run(argv, **kw):
            if argv[:2] == ["hc", "label"]:
                self.labelled.append(argv[2:])
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")

        for p in (mock.patch.object(secret, "me", lambda: {"address": "t4", "labels": me_labels or {}, "parent": None}),
                  mock.patch.object(secret, "remote", lambda: False),
                  mock.patch.object(secret, "warn_other_vault", lambda: None),
                  mock.patch.object(secret, "load", lambda: {"version": 1, "secrets": list(vault)}),
                  mock.patch.object(secret, "space_of", lambda t, m: "spB"),
                  mock.patch.object(secret, "hc_json", hc_json),
                  mock.patch.object(secret.subprocess, "run", run)):
            p.start()
            self.addCleanup(p.stop)

    def say(self, fn, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(fn(*args), 0)
        return out.getvalue()

    def test_a_second_asker_joins_the_open_ask(self):
        self.world({"t3": {ASK: "deploy the worker"}, "t4": {}, "t9": {}})
        out = self.say(secret.cmd_ask, NAME, "DNS records", False)
        self.assertIn("Joined the open ask for CLOUDFLARE_API_TOKEN (also asked by agent t3)", out)
        self.assertIn("one masked box", out)
        # its own reason goes on its own terminal, beside t3's: the box lists both
        self.assertEqual(self.labelled, [["t4", f"{ASK}=DNS records"]])

    def test_the_first_asker_opens_the_box(self):
        self.world({"t3": {}, "t4": {}})
        out = self.say(secret.cmd_ask, NAME, "deploy", False)
        self.assertIn("Asked the person for CLOUDFLARE_API_TOKEN", out)
        self.assertNotIn("Joined", out)
        self.assertEqual(self.labelled, [["t4", f"{ASK}=deploy"]])

    def test_already_kept_where_it_reaches_no_new_box(self):
        self.world({"t3": {ASK: "deploy"}, "t4": {}},
                   vault=[{"name": NAME, "scope": "machine", "machine": None, "space": None, "value": "v"}])
        out = self.say(secret.cmd_ask, NAME, "DNS records", False)
        self.assertIn("CLOUDFLARE_API_TOKEN is already kept for you: use it by name", out)
        self.assertEqual(self.labelled, [])

    def test_kept_only_for_another_space_is_asked_for(self):
        self.world({"t4": {}}, vault=[{"name": NAME, "scope": "space", "machine": None, "space": "spA", "value": "v"}])
        out = self.say(secret.cmd_ask, NAME, "DNS records", False)
        self.assertIn("Asked the person", out)
        self.assertEqual(self.labelled, [["t4", f"{ASK}=DNS records"]])

    def test_a_cancel_withdraws_only_its_own_ask(self):
        self.world({"t3": {ASK: "deploy"}, "t4": {ASK: "DNS records"}}, me_labels={ASK: "DNS records"})
        out = self.say(secret.cmd_cancel, NAME)
        self.assertIn("from you", out)
        self.assertEqual(self.labelled, [["t4", f"{ASK}="]])


if __name__ == "__main__":
    unittest.main()
