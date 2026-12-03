"""Append-only accounting for the shared launch-token buyback treasury.

The treasury is a shared wallet to avoid deploying a router for every coin.
This file therefore provides the missing invariant: a mint can be bought only
with the lamports credited to that mint.  Operators publish this JSONL file;
each credit and landed burn has a transaction signature, so the allocation is
auditable without trusting an aggregate wallet balance.

Credits are derived from the chain, not typed in: `sync` walks the treasury's
own transactions, reads every pump `distribute_creator_fees` that paid it and
credits the mint that instruction was for with exactly the lamports the
treasury received from it (`tag_ledger.classify`, the same reading the tag
bot uses for its own treasury). A credit is keyed by (signature, mint), so a
rescan, an overlapping run or a crashed one can never credit the same inflow
twice. `launch-credit` stays as a manual override with the same key.
"""
from __future__ import annotations

import json
from pathlib import Path
from time import time

from . import legs
from .rpc import RpcError

DEFAULT_LEDGER_PATH = Path("state/launch-buybacks.jsonl")


class LedgerError(ValueError):
    pass


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise LedgerError(f"{path}:{number}: invalid JSON") from exc
        if row.get("kind") not in {"credit", "burn", "cursor"} or not isinstance(row.get("mint"), str):
            raise LedgerError(f"{path}:{number}: not a launch buyback ledger row")
        rows.append(row)
    return rows


def summary(path: Path = DEFAULT_LEDGER_PATH) -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    seen = set()
    for row in _read(path):
        if row["kind"] == "cursor":
            continue
        key = (row["kind"], row.get("signature"), row["mint"])
        if key in seen:
            raise LedgerError(f"duplicate {row['kind']} signature {row.get('signature')}")
        seen.add(key)
        entry = out.setdefault(row["mint"], {"credited_lamports": 0, "spent_lamports": 0, "burned_raw": 0})
        if row["kind"] == "credit":
            entry["credited_lamports"] += int(row["lamports"])
        else:
            entry["spent_lamports"] += int(row["lamports"])
            entry["burned_raw"] += int(row.get("burned_raw", 0))
        if entry["spent_lamports"] > entry["credited_lamports"]:
            raise LedgerError(f"{row['mint']}: burns exceed credited treasury funds")
    for entry in out.values():
        entry["available_lamports"] = entry["credited_lamports"] - entry["spent_lamports"]
    return out


def _append(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(row, sort_keys=True, separators=(",", ":")) + "\n")


def credit(mint: str, lamports: int, signature: str, *, path: Path = DEFAULT_LEDGER_PATH) -> None:
    if lamports <= 0 or not signature:
        raise LedgerError("a positive lamport amount and source signature are required")
    if any(row.get("kind") == "credit" and row.get("signature") == signature and row["mint"] == mint
           for row in _read(path)):
        raise LedgerError(f"signature already recorded: {signature}")
    _append(path, {"at": int(time()), "kind": "credit", "mint": mint, "lamports": lamports,
                   "signature": signature, "treasury": legs.LAUNCH_BUYBACK_DESTINATION})


def record_burn(mint: str, lamports: int, burned_raw: int, signature: str, *, path: Path = DEFAULT_LEDGER_PATH) -> None:
    if lamports <= 0 or not signature:
        raise LedgerError("a positive spend and burn signature are required")
    available = summary(path).get(mint, {}).get("available_lamports", 0)
    if lamports > available:
        raise LedgerError(f"{mint}: attempted {lamports} lamports with only {available} credited")
    _append(path, {"at": int(time()), "kind": "burn", "mint": mint, "lamports": lamports,
                   "burned_raw": burned_raw, "signature": signature, "treasury": legs.LAUNCH_BUYBACK_DESTINATION})


# -- crediting from the chain ------------------------------------------------------------

SCAN_PAGE = 1_000
MAX_PAGES = 50      # 50,000 signatures in one run; more means seed a cursor instead


def cursor(path: Path = DEFAULT_LEDGER_PATH) -> dict | None:
    """The newest treasury signature a complete scan has read, or None."""
    found = None
    for row in _read(path):
        if row["kind"] == "cursor":
            found = row
    return found


def _walk(rpc, treasury: str, *, until: str | None, after_slot: int | None = None) -> list[dict]:
    """Newest-first signatures back to `until` (exclusive), or back to the
    first one below `after_slot`."""
    entries, before = [], None
    for _ in range(MAX_PAGES):
        page = rpc.signatures_for_address(treasury, before=before, until=until, limit=SCAN_PAGE)
        if after_slot is not None:
            kept = [e for e in page if (e.get("slot") or 0) >= after_slot]
            entries.extend(kept)
            if len(kept) < len(page):
                return entries
        else:
            entries.extend(page)
        if len(page) < SCAN_PAGE:
            return entries
        before = page[-1]["signature"]
    raise LedgerError(f"more than {MAX_PAGES * SCAN_PAGE} treasury signatures since the cursor; nothing was recorded")


def sync(rpc, *, path: Path = DEFAULT_LEDGER_PATH, treasury: str = legs.LAUNCH_BUYBACK_DESTINATION,
         write: bool = True, now: int | None = None) -> dict:
    """Credit every creator-fee payout the treasury has received since the
    last complete scan. Reads only; signs nothing.

    Walks the treasury's signatures back to the saved cursor, reads them
    oldest first, and for each landed transaction credits each mint whose
    `distribute_creator_fees` paid the treasury, by the lamports the treasury
    received under that instruction. Whatever else the treasury gained (a
    donation, a transfer not nested under a distribute) is reported as
    `unattributed` and credited to nobody.

    The cursor moves only after every signature was read; one the node cannot
    return yet stops the run without moving it. That is safe because credits
    are keyed by (signature, mint): the rescan finds them already recorded.
    With `write=False` nothing is touched and the rows are only returned.
    """
    from . import tag_ledger

    saved = cursor(path)
    try:
        entries = _walk(rpc, treasury, until=saved["signature"] if saved else None)
    except RpcError:
        # A node with short history forgets the cursor after a quiet spell and
        # refuses `until`. Rescan from the cursor's slot instead.
        if not saved or saved.get("slot") is None:
            raise
        entries = [e for e in _walk(rpc, treasury, until=None, after_slot=saved["slot"])
                   if e["signature"] != saved["signature"]]
    result = {"credited": [], "unattributed": [], "unread": [], "scanned": len(entries), "complete": True}
    if not entries:
        return result
    have = {(row["signature"], row["mint"]) for row in _read(path) if row["kind"] == "credit"}
    for entry in reversed(entries):
        if entry.get("err") is not None:
            continue
        signature = entry["signature"]
        tx = rpc.transaction(signature)
        if tx is None:
            result["unread"].append(signature)
            result["complete"] = False
            break
        credits, rest, why = tag_ledger.classify(tx, treasury)
        for mint, lamports in credits:
            if (signature, mint) in have:
                continue
            have.add((signature, mint))
            result["credited"].append({"mint": mint, "lamports": lamports, "signature": signature})
            if write:
                credit(mint, lamports, signature, path=path)
        if rest > 0:
            result["unattributed"].append({"signature": signature, "lamports": rest, "reason": why})
    if result["complete"] and write:
        _append(path, {"at": int(now if now is not None else time()), "kind": "cursor", "mint": "",
                       "signature": entries[0]["signature"], "slot": entries[0].get("slot"),
                       "treasury": treasury})
    return result
