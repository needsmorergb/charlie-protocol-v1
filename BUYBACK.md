# Two buy-and-burn routes

There are two separate routes:

* `python -m indexer buyback <launch-mint>` buys and burns that launched
  token. Its operator supplies that launch's budget.
* `python -m indexer charlie-buyback` buys and burns `$CHARLIE` only. It can
  use only the protocol collection wallet, where the protocol's 0.25% of each
  transaction accrues.

The commands refuse to substitute one route for the other. The latter's
landed burns are recorded by `python -m indexer.protocol_burns --out web`.

# Launch-token buyback treasury

Every new launch includes the fixed shared treasury address
`6BHusg5vZoagPDMe5xZzPhLSvkHiKcWwELYzwbMG7Bjo`. Its allocation is chosen
by the creator, alongside the incinerator and OPS allocations; those three
shares divide the remainder after the protocol's 0.25% of each transaction.
The address cannot be changed or removed, so a launch cannot redirect this
leg to a creator wallet.

This is a shared wallet rather than a new deployed router. Its public,
append-only `state/launch-buybacks.jsonl` ledger records each creator-fee
payout as a mint credit and each landed buy-and-burn as a mint debit. The
keeper refuses to spend more than a mint's recorded credit.

Crediting is automatic. `python -m indexer launch-sync` reads the treasury's
own transactions, finds each pump `distribute_creator_fees` that paid it and
credits that coin's mint with the lamports the treasury received from that
instruction. A credit is keyed by (signature, mint), so a rerun, an overlap
or a crashed run never credits one inflow twice, and any other SOL the
treasury receives (a donation, a transfer that no distribute made) is credited
to nobody. `launch-buyback.yml` runs it first, then spends, every hour while
the repository variable `BURN_LAUNCH_ENABLED` is `true`. The treasury should
also hold about 0.01 SOL that no mint is credited with, so the last credited
lamports of a mint can be spent without dipping into the wallet's own rent
and fee reserve (0.003 SOL, below).

```bash
# Read the chain and credit new payouts (--dry-run prints and writes nothing).
python -m indexer launch-sync --dry-run

# Manual override, same (signature, mint) key: record a payout by hand.
python -m indexer launch-credit <launch-mint> --sol 0.12 --signature <payout-signature>

# Dry run, then send one buy-and-burn. It uses at most 0.05 SOL and never
# exceeds this mint's credited balance.
python -m indexer launch-buyback <launch-mint> --wallet 6BHusg5vZoagPDMe5xZzPhLSvkHiKcWwELYzwbMG7Bjo
python -m indexer launch-buyback <launch-mint> --keypair treasury.json --send
```

The ledger is the allocation control; the shared wallet is an operator or
multisig custody arrangement, so its signers must publish the ledger and
transaction signatures for each payout and burn.

# Running the $CHARLIE leg without being its dev

**The short version.** Charlie Protocol's BURN leg is `SOL -> buy the token ->
SPL burn`, atomically, in one transaction (PROTOCOL.md sec.1 and sec.4). The
protocol program that would crank it from a coin's creator fees does not
exist yet, and $CHARLIE's fee split is `admin_revoked` -- nobody can point its
fees anywhere, its deployer included. But nothing in the leg's definition
says whose SOL it has to be. A holder can run the exact same leg from their
own wallet, and the indexer already counts what they burn. That is what
`python -m indexer charlie-buyback` does.

## How much SOL a crank leaves behind (`--sweep`)

`--sweep` spends what the wallet holds less a reserve, so the collection
wallet burns what has arrived instead of waiting for a round lot. The reserve
is the transaction's own cost: 5,000 lamports of network fee, 890,880 lamports
for the wallet's own rent exemption (it is never closed), and 2,039,280
lamports for the wrapped-SOL account the crank opens, funds and closes in one
transaction (the rent comes back, but the wallet carries it while the buy
runs). That is 2,935,160 lamports, rounded up to 0.003 SOL
(`buyback.STEADY_RESERVE_LAMPORTS`); a priority fee is added on top. It
applies once the wallet already holds a token account for the mint, which is
true of the collection wallet and the launch treasury. A wallet that has
never bought the token also pays for that account and for pump's volume
accumulator, and keeps the old 0.01 SOL figure for that first crank. The
smallest burn is 0.001 SOL, so a wallet holding more than 0.004 SOL burns.

## What it does, per crank

One transaction, eight instructions, built byte for byte from pump's
published PumpSwap IDL and SDK (`@pump-fun/pump-swap-sdk` 1.19.0), simulated
against mainnet before anything is signed:

1. compute budget (and an optional priority fee)
2. create your $CHARLIE token account if missing (idempotent)
3. create your wrapped-SOL account if missing (idempotent)
4. move the lot (default 0.05 SOL) into it and sync
5. PumpSwap `buy`: exactly `base_amount_out` tokens for at most the lot
6. SPL `burn` of those tokens (plus any held tokens you add with `--also-burn`)
7. close the wrapped-SOL account, returning whatever the buy did not spend

Both legs land or neither does. If the pool moves so the buy would cost
more than the lot, the whole transaction fails; nothing is overpaid and
nothing is left sitting in a token account.

### What the coin's page will show

The mint-wide burn walk records every burn against the mint, by anyone
(D-09). Each crank becomes a `burn_event` row:

| column | value | why |
|---|---|---|
| `source` | `spl_burn` | not pump's boost |
| `atomic` | `PASS` | a PumpSwap invocation shares the transaction |
| `protocol_attributed` | `0` | no protocol program cranked it (D-10) |

It counts toward *supply destroyed* and toward the page's "burned by hand,
not by boost" figure. It is **not** a protocol burn and the page will not
call it one; `BURN_ATOMIC`, narrowed to protocol burns (D-14), stays
not-applicable. After a crank, `python -m indexer scan <mint> --evidence
state/evidence.db` walks it into the record like any other burn.

### The loop, closed by hand

Every buy pays $CHARLIE's creator fee (0.30%-0.95% of the buy, by market-cap
tier) into the coin's creator vault, and $CHARLIE's split routes 100% of
that to its SOL burn address. So each crank does three things: it is buy
volume, it destroys token supply, and it feeds the SOL burn. That is the
loop the landing page describes, with a wallet standing in for the program.

## Before graduation: the same leg on the bonding curve

A coin spends most of its life -- all of it, for the 97% that never
graduate -- on pump's bonding curve, where there is no PumpSwap pool to buy
from. `indexer/curvebuy.py` runs the same leg there with pump's `buy_v2`:
the lot wrapped into wSOL, exact tokens out for at most the lot, then the
SPL burn and the unwrap in the same transaction. (The legacy `buy` answered
6062 BuybackFeeRecipientMissing on mainnet: pump now routes part of its
protocol fee to a buyback recipient, and only `buy_v2` names one.) Its 27
accounts, its args and the curve's arithmetic (`amount * virtual_sol /
(virtual_token - amount) + 1`, then the protocol and creator fees rounded
up) come from the deployed program's on-chain IDL, resolved by the deploy
repository's `probe_curve_buy` and accepted by mainnet; its `buyback`
workflow simulates the keeper's own transaction against a live curve on
every change. `python -m indexer charlie-buyback` picks the venue itself:
the curve while the coin is on it, the pool once it has graduated, and the
keeper switches over mid-run when graduation happens. A wallet that has
never traded on pump gets its volume accumulator created in the same
transaction, once.

## Using it

Python 3.11, standard library only. From the repository root:

```bash
# 1. dry run: read the pool, quote one lot, build, simulate. Signs nothing.
python -m indexer charlie-buyback --wallet 8SvEu1bvkhgaSkZW4XHLzfw8djd748KAVHMwvkYGfyr8

# 2. one real crank, from a Solana CLI keypair file
python -m indexer charlie-buyback --keypair keeper.json --send

# 3. the keeper: 0.05 SOL every hour until 2 SOL is committed,
#    burning 100,000 held tokens alongside each buy
python -m indexer charlie-buyback \
    --keypair keeper.json --send --every 3600 --max-total 2 --also-burn 100000

# burn held tokens outright (no swap, no price effect)
python -m indexer burn 8FhAXv2tfXUpyMbJsHDHX9zfiEb9PERzFWSY9sgLpump --keypair keeper.json --amount 1000000 --send
```

`scripts/Start-CharlieBuyback.ps1` wraps the same command for PowerShell,
with the same switches, logging each crank to a file.

Set `CHARLIE_RPC_URLS` (or `--rpc`) to the endpoint you want; the default
is the crowd-api gateway, the same endpoint every workflow reads through. Without `--send` nothing is ever signed, and the unsigned
transaction is printed for a browser wallet. With `--send`, a simulation that
reports an error stops the run before the key is used. A crank that lands is
read back through the indexer's own decoders and the result is printed:
tokens burned, swap present, atomic verdict.

**Use a dedicated keypair holding only what you mean to spend.** The file is
read once per crank and never printed or transmitted.

## Price action, honestly

A constant-product pool moves price by the buy's share of the quote reserve:
a lot of `q` SOL into a pool holding `Q` SOL moves price by roughly
`q / Q`. The dry run prints the exact figure (`price after`, `impact_bps`)
against the live reserves. Three things follow, and the tool says them
rather than leaving them to be discovered:

* **A single 0.05 SOL crank barely moves the price** on any pool with real
  depth -- by design (ARCHITECTURE.md sec.2: fixed lots that are never worth
  attacking). What a keeper produces is steady buy volume, a falling supply
  and a public, verifiable record, not a candle.
* **Burning your 16M held tokens reduces supply by about 1.7%.** It is a
  commitment device, and the page records it. It is not a buy and it moves
  no price on its own. `--also-burn` lets you retire it in tranches
  alongside real buys so each crank carries both.
* **Whatever moves the price is the SOL you put in**, and the budget cap is
  yours to set. A protocol that promised otherwise would be making the
  claim PROTOCOL.md sec.2 forbids ("does not create a price floor").

## What this is not

* Not enrollment. $CHARLIE's split cannot be changed; this changes nothing
  about it.
* Not a protocol crank. The SOL comes from a wallet, not a PDA: this is
  PROTOCOL.md sec.5's option 3, an operator keeper, and is labelled as such.
* Not tested on mainnet from this repository's build environment, which has
  no chain access. The derivations are pinned against pump's published
  mainnet examples and the byte layouts against pump's IDL and SDK; the
  first real run should be a dry run, and the simulation gate exists for
  exactly this.

## Where the code lives

`indexer/buyback.py` (the leg), `indexer/message.py` (legacy message
compilation, byte-identical to `enroll.message`), `indexer/ed25519.py`
(RFC 8032 signing, checked against the RFC's vectors and OpenSSL), and
`tests/test_buyback.py`, `tests/test_message.py`, `tests/test_ed25519.py`.
The source of truth for this project is `needsmorergb/charlie-protocol-v1`;
these modules belong there and should be carried across on the next publish.
