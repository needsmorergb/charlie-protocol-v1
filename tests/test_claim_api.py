"""`api/claim.py`, the "Collect fees" door: a coin's payout state and the
unsigned `distribute_creator_fees` transaction for a connected wallet. Driven
through `respond` with the distribute tests' fake chain; nothing reaches the
network and nothing is signed."""

from __future__ import annotations

import base64
import importlib.util
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from indexer import distribute, legs  # noqa: E402
from indexer.base58 import decode  # noqa: E402
from test_distribute import PAYER, crank_rpc  # noqa: E402
from test_indexer import CHARLIE  # noqa: E402

_spec = importlib.util.spec_from_file_location("api_claim", ROOT / "api" / "claim.py")
api_claim = importlib.util.module_from_spec(_spec)
sys.modules["api_claim"] = api_claim
_spec.loader.exec_module(api_claim)


def minimum(lamports: int, fees: int = 0) -> bytes:
    return lamports.to_bytes(8, "little") + fees.to_bytes(8, "little") + b"\x00"


def ask(rpc, **query):
    return api_claim.respond({k: [v] for k, v in query.items()}, rpc)


class TestStatus(unittest.TestCase):
    def test_a_vault_above_pump_s_minimum_is_ready(self):
        rpc = crank_rpc(vault_lamports=50_000_000)
        rpc.minimum_return = minimum(3_540_196)
        status, body = ask(rpc, mint=CHARLIE)
        self.assertEqual(status, 200)
        self.assertTrue(body["ready"])
        self.assertEqual(body["vault_lamports"], 50_000_000)
        self.assertEqual(body["minimum_lamports"], 3_540_196)
        self.assertNotIn("transaction", body, "no wallet, no transaction")

    def test_a_vault_below_the_minimum_waits_and_says_both_numbers(self):
        rpc = crank_rpc(vault_lamports=50_000_000)
        rpc.minimum_return = minimum(87_348_907)
        status, body = ask(rpc, mint=CHARLIE)
        self.assertEqual(status, 200)
        self.assertFalse(body["ready"])
        self.assertEqual(body["reason"], "waiting")
        self.assertEqual(body["vault_sol"], 0.05)
        self.assertAlmostEqual(body["minimum_sol"], 0.087348907)

    def test_an_unreadable_minimum_asks_pump_by_simulating(self):
        rpc = crank_rpc()
        rpc.minimum_return = "error"
        status, body = ask(rpc, mint=CHARLIE)
        self.assertTrue(body["ready"])
        self.assertIsNone(body["minimum_lamports"])
        rpc = crank_rpc()
        rpc.minimum_return = "error"
        rpc.simulate_logs = ["Program log: Insufficient fees for distribution. "
                             "Minimum vault balance needed: 9000000 lamports."]
        _status, body = ask(rpc, mint=CHARLIE)
        self.assertFalse(body["ready"])
        self.assertEqual(body["minimum_lamports"], 9_000_000)

    def test_rows_are_percentages_of_the_rest_with_the_protocol_by_label_only(self):
        _status, body = ask(crank_rpc(), mint=CHARLIE)
        text = json.dumps(body)
        self.assertNotIn(legs.TOLL_DESTINATION, text, "the collection wallet is never shown")
        self.assertNotIn("bps", text)
        by_kind = {r["kind"]: r for r in body["rows"]}
        self.assertEqual(by_kind["protocol"]["fixed"], "0.25% of each transaction")
        self.assertNotIn("percent_of_rest", by_kind["protocol"])
        self.assertEqual(by_kind["incinerator"]["percent_of_rest"], round(2000 * 100 / (10_000 - legs.TOLL_BPS), 2))
        self.assertEqual(sum(r.get("percent_of_rest", 0) for r in body["rows"]), 100.0)
        self.assertTrue(body["enrolled"])

    def test_a_graduated_coin_counts_the_amm_side_and_moves_it_first(self):
        rpc = crank_rpc(graduated=True, vault_lamports=1_000_000, amm_wsol=60_000_000)
        rpc.minimum_return = minimum(3_000_000)
        _status, body = ask(rpc, mint=CHARLIE)
        self.assertTrue(body["graduated"])
        self.assertEqual(body["payable_lamports"], 61_000_000)
        self.assertTrue(body["ready"])
        _status, built = ask(rpc, mint=CHARLIE, wallet=PAYER)
        self.assertEqual(built["units"], 31_000)

    def test_a_coin_with_no_split_is_a_404_in_words(self):
        from test_distribute import no_config_rpc
        status, body = ask(no_config_rpc(), mint=CHARLIE)
        self.assertEqual(status, 404)
        self.assertIn("nothing to distribute", body["error"])

    def test_a_bad_mint_or_wallet_is_refused_before_any_read(self):
        self.assertEqual(ask(None, mint="nope")[0], 400)
        self.assertEqual(ask(None, mint="")[0], 400)
        self.assertEqual(ask(None, mint=CHARLIE, wallet="nope")[0], 400)


class TestTheTransaction(unittest.TestCase):
    def test_a_ready_coin_builds_a_simulated_unsigned_tx_paid_for_by_the_wallet_only(self):
        rpc = crank_rpc(vault_lamports=50_000_000)
        rpc.minimum_return = minimum(3_540_196)
        status, body = ask(rpc, mint=CHARLIE, wallet=PAYER)
        self.assertEqual(status, 200)
        self.assertTrue(body["simulated"])
        raw = base64.b64decode(body["transaction"])
        self.assertEqual(raw[0], 1, "one signature slot")
        self.assertEqual(raw[1:65], b"\x00" * 64, "the slot is empty: nothing signs here")
        self.assertEqual(decode(body["signable"]), raw)
        message = raw[65:]
        self.assertEqual(message[0], 1, "exactly one required signer")
        self.assertEqual(message[4:36], decode(PAYER), "the wallet is the fee payer")
        self.assertIn(distribute.DISTRIBUTE_CREATOR_FEES, message)

    def test_below_the_minimum_nothing_is_built(self):
        rpc = crank_rpc(vault_lamports=50_000_000)
        rpc.minimum_return = minimum(87_348_907)
        status, body = ask(rpc, mint=CHARLIE, wallet=PAYER)
        self.assertEqual(status, 409)
        self.assertNotIn("transaction", body)
        self.assertFalse(body["ready"])

    def test_pump_declining_in_the_simulation_builds_nothing(self):
        rpc = crank_rpc()
        rpc.simulate_logs = ["Program log: Insufficient fees for distribution. "
                             "Minimum vault balance needed: 9000000 lamports."]
        status, body = ask(rpc, mint=CHARLIE, wallet=PAYER)
        self.assertEqual(status, 409)
        self.assertNotIn("transaction", body)

    def test_a_refused_simulation_returns_the_reason_and_no_transaction(self):
        rpc = crank_rpc()
        rpc.simulate_err = "AccountNotFound"
        status, body = ask(rpc, mint=CHARLIE, wallet=PAYER)
        self.assertEqual(status, 400)
        self.assertIn("holds no SOL", body["error"])
        self.assertNotIn("transaction", body)


class TestNoOAuthLeft(unittest.TestCase):
    def test_the_door_imports_no_x_sign_in_and_no_store(self):
        source = (ROOT / "api" / "claim.py").read_text(encoding="utf-8")
        for word in ("xapi", "claim_session", "indexer.kv", "OAuth", "cx_session"):
            self.assertNotIn(word, source)


if __name__ == "__main__":
    unittest.main()
