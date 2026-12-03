"""Collect fees: read a coin's payout state, and build the transaction that pays it.

The "Collect fees" page's server half, routed at `/api/claim`. pump holds a
coin's creator fees in a vault until somebody calls its permissionless
`distribute_creator_fees`, which pays every row of the coin's split directly.
This door lets a dev see what the vault holds and trigger that call.

* `GET ?mint=`: status JSON. The split's rows (as shares of the remainder, the
  protocol row by its fixed label), the creator vault, pump's per-coin minimum
  and whether the vault clears it.
* `GET ?mint=&wallet=`: the same, plus an unsigned `distribute` transaction
  with `wallet` as fee payer and nothing else, simulated before it is
  returned. The wallet signs; the page sends through `/api/launch?send=1`.

Anyone can trigger the payout and the SOL goes to the split's rows, never to
the caller. Nothing here holds a key, signs or sends. The logic lives in plain
functions returning `(status, body)`, so the tests drive it without a socket.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import traceback
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from indexer import distribute, legs, pump  # noqa: E402
from indexer.base58 import decode, encode  # noqa: E402
from indexer.message import MessageError, unsigned_transaction  # noqa: E402
from indexer.rpc import RpcClient, RpcError  # noqa: E402

BASE58 = set("123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz")
LAMPORTS = 1_000_000_000

# The row kinds the page labels. The protocol row carries no address on
# purpose: the page says "protocol" and never shows the collection wallet.
PROTOCOL, INCINERATOR, BUYBACK, WALLET = "protocol", "incinerator", "buyback", "wallet"


def _address(value: str) -> str | None:
    if not value or len(value) < 32 or len(value) > 44 or any(c not in BASE58 for c in value):
        return None
    try:
        raw = decode(value)
    except Exception:  # noqa: BLE001
        return None
    return value if len(raw) == 32 and encode(raw) == value else None


def _rpc():
    configured = os.environ.get("CHARLIE_RPC_URLS", "").strip()
    urls = [u.strip() for u in configured.split(",") if u.strip()]
    return RpcClient(urls) if urls else RpcClient()


def rows_of(built: distribute.Plan, shareholders) -> list[dict]:
    """The split as the page shows it. Non-protocol rows are a share of what
    is left after the protocol's row; the protocol row says its fixed rate in
    words. Basis points are never returned."""
    total = sum(bps for _address_, bps in shareholders)
    toll = built.toll_bps
    rest = total - toll
    out = []
    for address, bps in shareholders:
        if legs.TOLL_DESTINATION and address == legs.TOLL_DESTINATION:
            out.append({"kind": PROTOCOL, "label": "Protocol", "fixed": "0.25% of each transaction"})
            continue
        kind = (INCINERATOR if address == legs.SOL_BURN_INCINERATOR
                else BUYBACK if address == legs.LAUNCH_BUYBACK_DESTINATION else WALLET)
        label = {INCINERATOR: "Incinerator (burns SOL)", BUYBACK: "Buyback treasury"}.get(kind, "Wallet")
        row = {"kind": kind, "label": label,
               "percent_of_rest": round(bps * 100 / rest, 2) if rest > 0 else None}
        if kind == WALLET:
            row["address"] = address
        out.append(row)
    return out


def status_of(rpc, mint: str, wallet: str | None = None) -> tuple[int, dict]:
    """Read the coin. With `wallet`, also build and simulate the payout."""
    payer = wallet or distribute.STAND_IN_PAYER
    try:
        built = distribute.plan(rpc, mint, payer)
    except distribute.DistributeError as exc:
        return 404, {"error": str(exc)}
    except pump.DecodeError as exc:
        return 404, {"error": f"This is not a pump coin Charlie can read: {exc}"}
    holders = built.shareholders
    # `plan` keeps only the addresses; the row weights come from the config.
    config = pump.read_sharing_config(rpc, pump.read_bonding_curve(rpc, mint))
    payable = built.payable_lamports
    minimum = distribute.read_minimum(rpc, built, payer)
    required = legs.required_bps(mint)
    body = {
        "mint": mint,
        "enrolled": built.toll_bps >= required,
        "rows": rows_of(built, config.shareholders),
        "graduated": built.graduated,
        "vault_lamports": built.vault_lamports,
        "amm_lamports": built.amm_lamports,
        "payable_lamports": payable,
        "vault_sol": payable / LAMPORTS,
        "minimum_lamports": minimum,
        "minimum_sol": None if minimum is None else minimum / LAMPORTS,
        "shareholders": len(holders),
    }
    reason = None
    if minimum is not None and payable < minimum:
        reason = "waiting"
    elif wallet or minimum is None:
        # Ask pump itself when it has not told us its minimum, and always
        # before a transaction goes out for a wallet to sign.
        value = distribute.simulate(rpc, built.message)
        if value.get("err") is not None:
            body.update(ready=False, reason="refused", error=distribute.explain(value))
            return (400 if wallet else 200), body
        declined = distribute.declined(value)
        if declined is not None:
            body["minimum_lamports"] = declined
            body["minimum_sol"] = declined / LAMPORTS
            reason = "waiting"
        elif wallet:
            body.update(
                simulated=True, units=value.get("unitsConsumed"),
                transaction=base64.b64encode(unsigned_transaction(built.message)).decode(),
                signable=encode(unsigned_transaction(built.message)),
            )
    body["ready"] = reason is None
    if reason:
        body["reason"] = reason
        if wallet:
            body["error"] = "Not ready: the vault is below pump's minimum for this coin. Nothing was built."
            return 409, body
    return 200, body


def respond(query: dict, rpc=None) -> tuple[int, dict]:
    one = lambda k: (query.get(k) or [""])[0].strip()  # noqa: E731
    mint = _address(one("mint"))
    if mint is None:
        return 400, {"error": "Enter a coin's mint address."}
    wallet = None
    if one("wallet"):
        wallet = _address(one("wallet"))
        if wallet is None:
            return 400, {"error": "That is not a valid wallet address."}
    try:
        return status_of(rpc or _rpc(), mint, wallet)
    except MessageError as exc:
        return 400, {"error": f"This payout does not fit a transaction: {exc}"}
    except RpcError as exc:
        return 502, {"error": f"The chain answered an error: {exc}"}


class handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        try:
            status, body = respond(parse_qs(urlparse(self.path).query))
        except Exception:  # pragma: no cover - the last line of defence
            traceback.print_exc()
            status, body = 502, {"error": "Could not read the chain just now. Nothing was built."}
        payload = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(payload)
