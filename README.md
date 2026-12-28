# charlie_protocol

Charlie Protocol — a fee-routing and **verification** standard for pump.fun
coins.

Three legs (SOL burn, BURN, OPS), a set of invariants, and — the part nobody else
specifies — what a coin is permitted to *claim* about its fees in public.

- [**PROTOCOL.md**](PROTOCOL.md) — the spec: legs, modes, invariants, claims policy
- [**ARCHITECTURE.md**](ARCHITECTURE.md) — what goes on-chain, what does not, and why
- [**BUILDLOG.md**](BUILDLOG.md) — build-in-public log, append-only
- `indexer/` — the code, and the executable statement of the spec

Spec and implementation are in one repository on purpose. Every check in
`indexer/invariants.py` names the rule it enforces, what it expected and what it
found, so a claim in `PROTOCOL.md` and the code that tests it can be read side
by side.

## How a coin joins

A pump.fun coin joins by spending its one fee-split change. A split set on
the site carries three fixed rows (PROTOCOL.md sec.6): the protocol row, 0.25%
of each transaction; Solana's incinerator; and the shared buyback treasury.
The rest of the split is the dev's. There are three ways in:

- **`/launch`** creates a new coin and then sets its split. It takes two
  transactions and two wallet approvals, and can include a dev buy.
- **`/enroll`** sets the split on a coin that already exists.
- **A tag on X**: a post that tags [@CharlieSlugSOL](https://x.com/CharlieSlugSOL)
  can launch a coin; its requester signs in at `/claim` to collect its fees.

A permissionless crank (`python -m indexer distribute`) pays each enrolled
coin's fees out to its rows, and the protocol's share buys and burns $CHARLIE.

## Status

Stated plainly, because a project whose product is "every number ships with a
check that can fail" cannot open by overstating itself.

| | State |
|---|---|
| `indexer/` — reads sharing configs, runs the checks, builds the doors' transactions, cranks payouts and buy-and-burns | **built** · 1,449 offline tests (2026-12-02) |
| `program/` — `init_charlie_pool`, `init_route`, `set_route`, `distribute` | **written and deployed to devnet** at `GFA3nG9geMhpPXaExVLGYBtj6aJX7S125dLzv4EcXGiG` · 13 tests · **not deployed to mainnet**, which is the one-way door, held rather than blocked: its cost is measured in `BUILDLOG.md` |
| `web/` — `/`, `/launch`, `/enroll`, `/coins` (the directory), `/coin/<mint>` (also `/verify/<mint>`), `/claim`, `/dilution`, `/buildlog`, `/phases`, `/flywheel` | **built and deployed** |
| `api/` — `launch`, `enroll` and `buy` build unsigned transactions for the user's wallet; `verify` and `coins` serve live reads; `claim` signs a tag requester in with X. None of them signs a transaction | **built and deployed** |

Deployed at [charlieprotocol.fun](https://charlieprotocol.fun). Intake is
**submission-driven** (D-33/D-34): there is no cadence over enumerated
configs and no chain-wide crawl on any automatic path — a coin is measured
because someone opened an issue asking for it, on the public queue at
[`needsmorergb/charlie-protocol-site`](https://github.com/needsmorergb/charlie-protocol-site/issues).
`indexer/coverage.py`'s `sweep()` and the `enumerate` subcommand remain as a
working, tested, deliberately dormant offline research tool (D-36) — the
only way to answer "how many coins have a config at all" if that is ever
asked again, wired into nothing. Enrolled coins are the one exception to
submission: a coin is enrolled because its split pays the protocol row, so
`indexer/enrolled.py` finds those configs on chain by that row, and the
directory and the crank see a new coin without anyone filing an issue.

Of the indexer's checks, `CONFIG_MINT`, `SPLIT_SUM`,
`SOL_BURN_UNSPENDABLE`, `SOL_BURN_BALANCE`, `BURN_SUPPLY`, `BURN_IRREVERSIBLE` and
`OPS_ROUTED` compute real `PASS`/`FAIL` against stored evidence, not a
placeholder. `BURN_SPEND` stays `UNCHECKED` — by construction, not by
omission: it needs recorded fee claims at a BURN destination, and no coin has
a BURN destination while the protocol program is not deployed. `UNCHECKED`
is not a soft pass: it withholds its figure exactly as hard as `FAIL` does,
and every check states why in one sentence.

`BURN_ATOMIC` needs its own paragraph because it means two different things
at two different levels, and conflating them was a mistake this project made
once already, corrected on the record rather than quietly. At the
per-transaction level, `scan.classify_atomicity` classifies each of
$CHARLIE's 29 recorded boost-crank burns individually, and all 29 classify
`PASS`. That is not the same claim as the aggregate `BURN_ATOMIC` check
`observe()` reports: the mint-wide burn walk is incomplete
(`state/evidence/discrepancy.jsonl`'s `walk_complete: 0`), so no aggregate
atomicity verdict is claimed for $CHARLIE today. Separately, as of D-14,
`BURN_ATOMIC` is narrowed to gate only protocol-attributed burns (D-10) —
PROTOCOL.md sec.4's atomicity requirement is about the protocol's own BURN
leg, not third-party burns. $CHARLIE has zero protocol-attributed burns (no
protocol program exists yet), so `BURN_ATOMIC` reads not-applicable for
$CHARLIE, and for every coin, until phase 5.

$CHARLIE specifically: `SOL_BURN_UNSPENDABLE` passes. Its SOL burn address is
`burn111…111`, a burn address, and SOL sent there is out of circulation and
stays there — the check asks whether SOL can come back, not whether the
address was derived by a program. An earlier version of it demanded program
derivation from every coin and printed a red FAIL on this one for not using a
program that does not exist yet; that was a category error and it is
retracted. Its config is `admin_revoked`, so no key its admin or Charlie holds
can change the split; only pump's own `admin_cto` could reset it.

A burn to `burn111…111` **is a burn**, counted as the incinerator's are: the
SOL is out of circulation and no key brings it back. The two destinations
differ in mechanism, and PROTOCOL.md section 3 states how — the runtime
destroys what the incinerator is credited, while `burn111…111` holds it
unspendably — but neither leaves the SOL in circulation.

No SOL burn total is published for $CHARLIE **yet**, and the reason is now
only that the walk which assembles it has not run. Because the address is
shared, the total comes per transaction rather than from the balance, exactly
as attribution already works for the incinerator. `SOL_BURN_BALANCE` reads
UNCHECKED until then, and an absence of evidence is never a total.
The opening-balance mechanism
(EVID-02) is built and tested but dormant on live data until dedicated PDA
vaults exist (phase 5) — every SOL burn destination today is the grandfathered
shared address, which the mechanism deliberately excludes (D-06/D-07).
[`state/RECONCILIATION.md`](state/RECONCILIATION.md) is the committed,
reproducible record of $CHARLIE's exact residual, correct as of a named
observation.

The plan for closing that runs to five phases, and "done" for each one means a
check that currently reads `UNCHECKED` returns `PASS` or `FAIL` — not that code
exists. The public surface lands in phase 3, deliberately ahead of the deploy
gate rather than behind it. The program is phase 4: it is written and deployed
to devnet, and it is not deployed to mainnet. Which phases the checks currently
call complete is at [`/phases`](https://charlieprotocol.fun/phases), graded by
those checks rather than asserted here.

## Running the indexer

Python 3.11, standard library only. No install step, no dependency tree — a
verifier you have to build an environment for is a verifier fewer people will
ever run.

```bash
python -m indexer observe 8FhAXv2tfXUpyMbJsHDHX9zfiEb9PERzFWSY9sgLpump
```

**COV-01: this works for any pump coin with a sharing config, whether or not
it has ever been submitted here.** `observe()` takes a mint and a registry
and consults no allowlist, no enrollment flag and no consent table — replace
the mint above with any pump.fun coin's mint address and run the same
command to get its checks yourself.

`--store` appends the observation to `state/observations.jsonl`, `--json` gives
one record per line, `--rpc` (or `CHARLIE_RPC_URLS`) chooses endpoints.

```bash
python -m indexer log --mint <mint>          # replay the append-only record
python -m indexer derive <mint> --program X  # the vault PDAs for a coin
python -m indexer scan <mint> --evidence      # walk SOL burn/OPS inflows and burns into evidence
python -m indexer reconcile <mint> --evidence --write   # EVID-10's residual, as of an observation
```

Exit codes: `0` every check that ran passed · `1` a check FAILED · `2` the coin
could not be observed at all.

## Tests

```bash
python -m unittest discover -s tests -t tests
```

Offline, no network. Every account fed to a decoder is built byte by byte, so a
layout change in pump's program surfaces as a failing decode rather than as a
wrong number in a published post.

The enrollment page's own script is JavaScript living inside a Python string, so
it is executed under `node` rather than merely rendered. `node` is not a
dependency: without it those tests skip and the rest still run. Before
publishing, require it, so a skip cannot pass for a pass:

```bash
CHARLIE_REQUIRE_NODE=1 python -m unittest discover -s tests -t tests
```

## Relationship to the other repos

This repository holds the implementation, the specs and the tests.
`charlie-protocol-site` is what Vercel deploys, and it carries a copy of
`indexer/`, `api/` and `vercel.json` so its functions and its GitHub Actions
can run. That copy is real, and it drifted: production had a whole rendered
section this repository had never seen, and a rewritten check whose old
meaning the tests here were still asserting.

So the copy is compared rather than remembered:

```bash
python tools/shared_sync.py --against ../charlie-protocol-site   # a local checkout
python tools/shared_sync.py --against-branch main                # what GitHub serves
python tools/shared_sync.py --copy-to ../charlie-protocol-site   # the only sync direction
```

`tests/test_shared_sync.py` recomputes the shared list from the import graph,
so a new module cannot be quietly left out of it, and both repositories run
the comparison on every push. Point `CHARLIE_SITE_REPO` at a deploy checkout
to have the suite here compare against it too:

```bash
CHARLIE_SITE_REPO=../charlie-protocol-site python -m unittest discover -s tests -t tests
```

- **`charlie_xbot`** — private. The $CHARLIE burn watcher, live since
  2026-08-23. Predates the protocol and implements one leg of it. Where the
  hand-rolled base58, ed25519, PDA derivation and transaction building came
  from.
