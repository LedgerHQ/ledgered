from unittest import TestCase

from ledgered.manifest.cmake import is_ledger_app


class TestIsLedgerApp(TestCase):
    def test_call(self):
        self.assertTrue(is_ledger_app("ledger_app(\n  NAME Demo\n)"))
        self.assertTrue(is_ledger_app("include(x)\nledger_app (NAME Demo)"))
        self.assertTrue(is_ledger_app("Ledger_App(NAME Demo)"))

    def test_no_call(self):
        self.assertFalse(is_ledger_app(""))
        self.assertFalse(is_ledger_app("project(foo)\nadd_executable(foo main.c)"))
        self.assertFalse(is_ledger_app("include($ENV{BOLOS_SDK}/cmake/LedgerApp.cmake)"))

    def test_ignored(self):
        self.assertFalse(is_ledger_app("# ledger_app(NAME Demo)"))
        self.assertFalse(is_ledger_app("#[[ ledger_app(NAME Demo) ]]"))
        self.assertFalse(is_ledger_app('message("ledger_app(")'))
        self.assertFalse(is_ledger_app("my_ledger_app(NAME Demo)"))
