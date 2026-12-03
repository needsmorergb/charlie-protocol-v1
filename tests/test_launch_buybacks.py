import tempfile
import unittest
from pathlib import Path

from indexer import launch_buybacks


class TestLaunchBuybackLedger(unittest.TestCase):
    def test_credit_then_burn_tracks_one_mint_and_refuses_overspend(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ledger.jsonl"
            launch_buybacks.credit("mint-a", 50_000_000, "credit-sig", path=path)
            launch_buybacks.record_burn("mint-a", 40_000_000, 123, "burn-sig", path=path)
            self.assertEqual(launch_buybacks.summary(path)["mint-a"], {
                "credited_lamports": 50_000_000, "spent_lamports": 40_000_000,
                "burned_raw": 123, "available_lamports": 10_000_000,
            })
            with self.assertRaises(launch_buybacks.LedgerError):
                launch_buybacks.record_burn("mint-a", 10_000_001, 1, "too-much", path=path)

    def test_signature_cannot_be_reused_for_the_same_mint(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "ledger.jsonl"
            launch_buybacks.credit("mint-a", 1, "same", path=path)
            with self.assertRaises(launch_buybacks.LedgerError):
                launch_buybacks.credit("mint-a", 1, "same", path=path)
            # One transaction can pay two coins, so the key is (signature, mint).
            launch_buybacks.credit("mint-b", 1, "same", path=path)


# -- crediting from the chain ---------------------------------------------------------------

import sys  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_tag_ledger import MINT, OTHER_MINT, TREASURY, distribute_tx  # noqa: E402

from indexer.rpc import RpcError  # noqa: E402


class FakeChain:
    """A treasury's history, newest first, answering the two calls `sync` makes."""

    def __init__(self, history, *, forget_cursor=False):
        self.history = list(history)              # [(signature, tx_or_None, err)]
        self.forget_cursor = forget_cursor
        self.fetched = []

    def signatures_for_address(self, address, before=None, until=None, limit=1000):
        sigs = [s for s, _tx, _e in self.history]
        if until is not None and self.forget_cursor:
            raise RpcError(-32020, "not found", "getSignaturesForAddress")
        start = sigs.index(before) + 1 if before else 0
        end = sigs.index(until) if until in sigs else len(sigs)
        rows = [{"signature": s, "slot": 400_000_000 + len(sigs) - i, "err": e}
                for i, (s, _tx, e) in enumerate(self.history)][start:end]
        return rows[:limit]

    def transaction(self, signature):
        self.fetched.append(signature)
        return dict(self.history_map()[signature]) if self.history_map()[signature] else None

    def history_map(self):
        return {s: tx for s, tx, _e in self.history}


class TestSyncFromTheChain(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "ledger.jsonl"

    def sync(self, chain, **kw):
        return launch_buybacks.sync(chain, path=self.path, treasury=TREASURY, now=1, **kw)

    def test_a_payout_credits_its_mint_with_what_the_treasury_received(self):
        chain = FakeChain([("sig1", distribute_tx((MINT,), treasury_gain=4_000_000), None)])
        result = self.sync(chain)
        self.assertEqual(result["credited"], [{"mint": MINT, "lamports": 4_000_000, "signature": "sig1"}])
        self.assertEqual(launch_buybacks.summary(self.path)[MINT]["available_lamports"], 4_000_000)

    def test_a_rescan_never_credits_the_same_inflow_twice(self):
        chain = FakeChain([("sig1", distribute_tx((MINT,), treasury_gain=4_000_000), None)])
        self.sync(chain)
        again = self.sync(chain)
        self.assertEqual(again["credited"], [])
        self.assertEqual(launch_buybacks.summary(self.path)[MINT]["credited_lamports"], 4_000_000)

    def test_a_crash_before_the_cursor_moved_is_repaired_by_the_rescan(self):
        chain = FakeChain([("sig1", distribute_tx((MINT,), treasury_gain=4_000_000), None)])
        self.sync(chain)
        rows = [line for line in self.path.read_text().splitlines() if '"cursor"' not in line]
        self.path.write_text("\n".join(rows) + "\n")          # the cursor row was never written
        again = self.sync(chain)
        self.assertEqual(again["credited"], [])                # the credit was found already recorded
        self.assertEqual(launch_buybacks.summary(self.path)[MINT]["credited_lamports"], 4_000_000)

    def test_the_cursor_means_old_signatures_are_not_fetched_again(self):
        old = ("sig1", distribute_tx((MINT,), treasury_gain=4_000_000), None)
        chain = FakeChain([old])
        self.sync(chain)
        chain.history.insert(0, ("sig2", distribute_tx((OTHER_MINT,), treasury_gain=2_000_000), None))
        chain.fetched.clear()
        result = self.sync(chain)
        self.assertEqual(chain.fetched, ["sig2"])
        self.assertEqual(result["credited"][0]["mint"], OTHER_MINT)

    def test_two_mints_in_one_transaction_are_credited_separately(self):
        tx = distribute_tx((MINT, OTHER_MINT), treasury_gain=3_000_000)
        result = self.sync(FakeChain([("sig1", tx, None)]))
        self.assertEqual({(c["mint"], c["lamports"]) for c in result["credited"]},
                         {(MINT, 3_000_000), (OTHER_MINT, 3_000_000)})
        summary = launch_buybacks.summary(self.path)
        self.assertEqual(summary[MINT]["available_lamports"], 3_000_000)
        self.assertEqual(summary[OTHER_MINT]["available_lamports"], 3_000_000)

    def test_failed_and_unrelated_transactions_credit_nobody(self):
        failed = distribute_tx((MINT,), treasury_gain=4_000_000, err={"InstructionError": [0, "x"]})
        donation = distribute_tx((MINT,), treasury_gain=5_000_000)
        donation["meta"]["innerInstructions"] = []     # the gain was not paid by any distribute
        result = self.sync(FakeChain([("sig2", donation, None), ("sig1", failed, "err")]))
        self.assertEqual(result["credited"], [])
        self.assertEqual(result["unattributed"][0]["lamports"], 5_000_000)
        self.assertEqual(launch_buybacks.summary(self.path), {})

    def test_an_unreadable_transaction_stops_the_scan_and_holds_the_cursor(self):
        chain = FakeChain([("sig2", None, None), ("sig1", distribute_tx((MINT,), treasury_gain=4_000_000), None)])
        result = self.sync(chain)
        self.assertFalse(result["complete"])
        self.assertEqual(result["unread"], ["sig2"])
        self.assertIsNone(launch_buybacks.cursor(self.path))
        self.assertEqual(launch_buybacks.summary(self.path)[MINT]["available_lamports"], 4_000_000)

    def test_dry_run_writes_nothing(self):
        chain = FakeChain([("sig1", distribute_tx((MINT,), treasury_gain=4_000_000), None)])
        result = self.sync(chain, write=False)
        self.assertEqual(len(result["credited"]), 1)
        self.assertFalse(self.path.exists())

    def test_a_node_that_forgot_the_cursor_is_walked_by_slot(self):
        chain = FakeChain([("sig1", distribute_tx((MINT,), treasury_gain=4_000_000), None)])
        self.sync(chain)
        chain.history.insert(0, ("sig2", distribute_tx((OTHER_MINT,), treasury_gain=2_000_000), None))
        chain.forget_cursor = True
        result = self.sync(chain)
        self.assertEqual([c["mint"] for c in result["credited"]], [OTHER_MINT])

    def test_a_mint_cannot_spend_what_another_was_credited(self):
        self.sync(FakeChain([("sig1", distribute_tx((MINT,), treasury_gain=4_000_000), None)]))
        with self.assertRaises(launch_buybacks.LedgerError):
            launch_buybacks.record_burn(OTHER_MINT, 1_000_000, 1, "burn-x", path=self.path)

    def test_a_manual_credit_for_the_same_inflow_is_refused(self):
        self.sync(FakeChain([("sig1", distribute_tx((MINT,), treasury_gain=4_000_000), None)]))
        with self.assertRaises(launch_buybacks.LedgerError):
            launch_buybacks.credit(MINT, 4_000_000, "sig1", path=self.path)

    def test_the_cursor_row_does_not_disturb_the_summary_or_the_site_reader(self):
        self.sync(FakeChain([("sig1", distribute_tx((MINT,), treasury_gain=4_000_000), None)]))
        self.assertEqual(set(launch_buybacks.summary(self.path)), {MINT})
        self.assertEqual(launch_buybacks.cursor(self.path)["signature"], "sig1")
