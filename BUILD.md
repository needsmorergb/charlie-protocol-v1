# Charlie Protocol — build specification

What to build, with every number taken from the chain rather than from a
document. Companion to `PROTOCOL.md` (the rules), `ARCHITECTURE.md` (the
system) and `FEE-ROUTING.md` (why the shape is what it is).

Every fact in section 1 was measured against mainnet through crowd-api on
2026-09-03, and every one of them is reproducible: the `trace`, `collector`,
`reset` and `graduated` workflows in the site repository re-run the tools that
produced them. Where a claim rests on one coin rather than several, or on a
simulation rather than a landed transaction, it says so.

---

## 1. Measured

### The instructions

| | |
|---|---|
| Fee-share program | `pfeeUxB6jkeY1Hxd7CsFCAjcbHA9rWtchMGdZ6VojVZ` |
| `create_fee_sharing_config` | disc `c34e564c6f34fbd5`, no args, sole signer `payer` |
| `update_fee_shares_v2` | disc `6ffb31064e4e6a12`, signer `authority` |
| `distribute_creator_fees` | disc `a572670079cef751`, **no signer**, 7 accounts, no AMM accounts |
| `distribute_creator_fees_v2` | disc `ffcb134ff444089f`, signer `payer` |
| `pump_amm::transfer_creator_fees_to_pump` | disc `8b348655e4e56cf1`, **no signer**, no floor |
| `pump_amm::migrate_pool_coin_creator` | **no signer** |
| `transfer_fee_sharing_authority` | **dead**, `6023 DeprecatedInstruction`, for every caller |
| `revoke_fee_sharing_authority` | **dead**, `6023`, for every caller |

### The rules

| Fact | Evidence |
|---|---|
| A split may be updated exactly once | `6024 FeeSharesAlreadyUpdated - Reward split can only be updated once` |
| Spending the update sets `admin_revoked` | post-simulation config bytes after create + update in one transaction |
| Since revoke is dead, `admin_revoked` can ONLY mean the update was spent | `6023` for every caller of `revoke_fee_sharing_authority` |
| `create_fee_sharing_config` makes admin = the coin's creator | decoded `CreateFeeSharingConfigEvent` + post-state, three coins |
| A stranger cannot create a coin's config | `6016 NotAuthorized` |
| Creation leaves the one-shot unspent | create + `update_fee_shares_v2` in one transaction, simulated OK |
| Creation migrates `bonding_curve.creator` to the config PDA | curve bytes before and after, three coins |
| Remaining accounts must be the shareholders in config order | `6054` |
| The ONLY refused recipient is an **executable** account | `6052`; `6070` fired on nothing |
| A recipient that does not exist is paid | 0 → 49,189,376 lamports, measured |
| A non-executable PDA is paid, whoever owns it | 49,189,376 to PDAs owned by pump and by the fee-share program |
| The incinerator is paid | 0 → 19,843,224 lamports, reproduced across two runs |
| `Pool.coin_creator` is the sharing config after graduation | 343 of 343 graduated enrolled coins |
| Graduated fees are wSOL in an AMM account, invisible to `distribute_creator_fees` | six coins: 0 paid alone, full balance paid after the AMM transfer |
| ~3.2% of configs have graduated | 343 of 10,599 sampled |
| ~95% of fresh launches have no config at all | 41 of 43 sampled from the launch stream |
| A fresh launch that HAS a config already spent its one-shot | 10 of 10 sampled |

### The reset matrix

Only one address on Solana can reset a config, and it is not the dev:

| caller | `reset_fee_sharing_config` / `_v2` |
|---|---|
| the config's own admin | `6016 NotAuthorized`, **charged to `global`** |
| a stranger | `6016` |
| pump `Global.authority` | `6016` |
| pump `Global.set_creator_authority` | `6016` |
| pump `Global.admin_set_creator_authority` | **succeeds** |

A successful reset re-arms the one-shot and rewrites the shareholders, but it
pays accrued fees to the **outgoing** split first: the old shareholder received
49,189,376 lamports and the resetter received zero. Rests on one coin's complete
matrix; a second reproduced every refusal it reached before an RPC 429 ended
the run.

### The minimum is a per-coin gate

`distribute_creator_fees` declines (logs `Insufficient fees for distribution.
Minimum vault balance needed: N` and returns success, moving nothing) when the
creator vault holds less than `minimum_required` for that coin. The number is
per coin and varies: measured 3,540,196, 3,901,440 and
87,348,907 lamports on three enrolled coins. Earlier runs recorded
810,624, 1,781,760 and 1,621,248. This doc does not claim why it varies.

**Read it per coin with `get_minimum_distributable_fee`** (simulated; return
data `minimum_required`, `distributable_fees`, `can_distribute`). Never hardcode
it. The crank (`indexer/distribute.py`) reads it before simulating the
distribution and waits while the vault is below it; if the read fails it falls
back to simulating the distribution and parsing pump's decline. An earlier
run saw `can_distribute = True` next to `distributable_fees = 0`, so treat
`minimum_required` as the gate and do not lean on `can_distribute` alone. The AMM
side retains its own reserve, 1,855,569 lamports in the vault ATA.

---

## 2. What needs a program, and what does not

The SOL burn leg needs no program of ours when the incinerator is a pump
shareholder directly — measured, and 419 configs already do it. Under the
collector shape below, pump no longer pays the incinerator; **we** do, and that
path has never been measured because the program does not exist. It is the one
thing on the devnet checklist in section 8.

The program exists for three things:

1. **The $CHARLIE toll**, unavoidable only if taken where the dev cannot reach.
2. **Buy-and-burn**, because SOL cannot destroy a token without a swap.
3. **A split the dev can change**, since pump's is one-shot and permanent.

---

## 3. Constants

```
TOLL_BPS = 2500                 25% of the creator fee
                                advertised as 0.24% of every trade
```

A quarter of the creator fee, which is not one number. What the protocol
advertises is a share of the TRADE, because that is how every comparable
protocol quotes its rate and a share of a fee nobody outside this repository
has heard of reads as smaller than it is. Both schedules were read from
pump's own `FeeConfig` accounts on 2026-09-04, and they are shaped very
differently:

**On the bonding curve** — `8Wf5TiAheLUqBrKXeYg2JtAFFMWtKdG2BSFgqUcPVwTt`, a
single tier at every market cap:

```
creator 30 bps        0.30% of volume        toll 0.075% of volume
```

**After graduation** — `5PHirr8joyTMp9JMm6nW7hNDVyEYdkzDqazxPD7RaTjx`, 25
tiers, and the creator fee FALLS as market cap rises:

| market cap | creator fee | toll, as a share of volume |
|---|---|---|
| >= 420 SOL | 95 bps | **0.2375%** |
| >= 4,420 SOL | 75 bps | 0.1875% |
| >= 19,650 SOL | 60 bps | 0.1500% |
| >= 49,120 SOL | 30 bps | 0.0750% |
| >= 68,770 SOL | 20 bps | 0.0500% |
| >= 88,400 SOL | 10 bps | 0.0250% |
| >= 98,240 SOL | 5 bps | 0.0125% |

**The advertised number is the first row, rounded: 0.24% of every trade.**
That is the tier a coin lands on the moment it graduates, which is where a
coin that has just enrolled actually trades, and it is the largest of the
seven. Quoting it is honest only alongside the fee it is a share of, so
every surface that shows `0.24%` also shows the 25% and pump's schedule --
`indexer/legs.py::share_of_volume_percent` derives the figure from
`TOLL_BPS` so the two cannot drift, and `tests/test_landing_copy.py` fails
if the trade figure ever appears on the landing page without them.

The famous 0.05% floor is real but it is the LARGE-cap rate, and a coin only
reaches it above roughly 98,240 SOL of market cap. Everything below that pays
more, and small caps pay the most.

At $1,000,000 of daily volume:

| where the coin is | creator fee/day | toll/day |
|---|---|---|
| on the curve, any size | $3,000 | **$750** |
| graduated, ~420 to 1,470 SOL mcap | $9,500 | $2,375 |
| graduated, ~49,120 SOL mcap | $3,000 | $750 |
| graduated, above 98,240 SOL mcap | $500 | $125 |

**Why 2500, having shipped at 500.** The rate started at 1000, on an
assumption that turned out to be wrong: that a coin doing real volume sits at
the 5 bps rate. It does not, because the rate tracks market cap and not
volume, so the typical coin pays 30 to 95 bps. 500 was set against that
correction, and it was set against nothing else -- no comparable was in view.

The comparable is snowball, which took 0.5% of every trade across its coins
and spent it buying and burning its own token. At 500 bps this protocol's
equivalent was 0.0475% of a trade at the graduation tier: about a tenth of
what a coin joining snowball was contributing to the same mechanism, funding
a $CHARLIE buy-and-burn a tenth the size. The choice was to fund the leg
comparably or to run a mechanism that could not compete for attention with
the one it is modelled on. 2500 bps puts it at 0.2375%, roughly half of
snowball's, and the dev still keeps three quarters of the fee.

**The rate is forward-only.** pump makes a split permanent: once the config's
one change is spent no key can alter it, the coin's own admin included. So a
coin that enrolled at 500 cannot pay 2500 however much it wants to, and
holding it to a rate that did not exist when it signed would un-enrol it for
something it had no way to do differently. `legs.ENROLLED_AT` records what
each coin enrolled at, `legs.required_bps(mint)` holds each coin to its own
rate, and `legs.lowest_required_bps()` is how wide the on-chain scan has to
cast to still find them.

**Why not lower.** The toll's job includes paying for its own movement. The
crank refuses to run until `L * TOLL_BPS / 10000` exceeds a multiple of the
reimbursement, so the rate does not decide whether the mechanism works, it
decides how long a quiet coin waits before a distribution is worth making. At
50 bps that wait becomes indefinite for the whole long tail: a distribution at
pump's reserve yields about 4,000 lamports of toll against two transactions of
gas. At 500 it is roughly 40,000 lamports, which moves; at 2500, roughly
200,000, which moves on a quieter coin.

**The schedule is pump's to change.** Both `FeeConfig` accounts name
`FFWtrEQ4B4PKQoVuHYzZq8FabGkVatYzDpEVHsK5rrhF` as admin, which is pump's own
Global authority. Every figure above is today's, not a guarantee, and
`tools/fee_tiers.py` re-reads them in one account fetch.

**`TOLL_BPS` is also written into `charlie_pool` at initialisation, and
`distribute` asserts the constant and the stored value agree.** A constant
compiled into BPF is not on-chain state, and a protocol that asks strangers to
recompute its numbers cannot ask them to reproduce a build first. Stored, the
toll is one `getAccountInfo` away.

---

## 4. Accounts

```
route(mint)      = PDA(["route",   mint])   the dev's split, changeable
collector(mint)  = PDA(["collect", mint])   receives the whole creator fee
burn_pool(mint)  = PDA(["burn",    mint])   the coin's own buy-and-burn leg
charlie_pool     = PDA(["charlie"])         global; the toll, and TOLL_BPS
incinerator      = 1nc1nerator11111111111111111111111111111111
```

`route`:

```
sol_burn_bps   u16     to the incinerator
own_burn_bps   u16     to burn_pool(mint)
ops_bps        u16     to ops_address
ops_address    pubkey  an ordinary wallet
last_distrib   i64
bump           u8
```

Enforced on every write:

```
sol_burn_bps + own_burn_bps + ops_bps == 10000 - TOLL_BPS
```

There is no authority field. **`init_route` and `set_route` check the signer
against the coin's LIVE `sharing_config.admin`**, so the split follows the coin
rather than the wallet that happened to enroll it. That is safe precisely
because admin can no longer move: `transfer_fee_sharing_authority` is dead at
`6023`, and only pump's reset can install a new one. If pump ever does reset a
config, control of `route` follows the new admin, and the page should say so.

---

## 5. Instructions

```
init_route(mint, sol_burn_bps, own_burn_bps, ops_bps, ops_address)
    signer == sharing_config.admin
    refuse when bonding_curve.cashback is true          (section 6)
    refuse when the coin's quote mint is not wSOL
    creates route(mint) and collector(mint), rent exempt

set_route(mint, sol_burn_bps, own_burn_bps, ops_bps, ops_address)
    same signer check, same invariant, any time, as often as the dev likes

distribute(mint)                                        permissionless
    L = collector lamports - rent exempt minimum
    refuse unless L * TOLL_BPS / 10000 > k * reimbursement
    L * TOLL_BPS      / 10000 -> charlie_pool
    L * sol_burn_bps  / 10000 -> incinerator
    L * own_burn_bps  / 10000 -> burn_pool(mint)
    L * ops_bps       / 10000 -> route.ops_address
    the division remainder stays in the collector
    caller reimbursed min(actual fee, cap_bps * L / 10000), NO tip

crank_burn(mint)                                        permissionless
crank_charlie_burn()                                    permissionless
    atomic: pull -> swap -> SPL burn, one instruction
    lot = min(0.05 SOL, available), floor at rent exempt + fee
    per-coin cooldown, in-program bound, capped reimbursement
```

**Reimbursement pays the fee and never more.** A fixed tip is an extractable
bounty: a griefer with `ops_address` set to themselves calls `distribute` at
every interval boundary on their own coin and skims it, funded pro rata by the
toll and both burn legs. The crank's incentive is the ops share and the
protocol's own operation, not a bounty. And gating on `L` rather than on a
clock means a distribution that cannot pay for itself simply waits.

**The lot is `min(0.05 SOL, available)`.** A fixed 0.05 lot strands every
residue smaller than a lot, forever, in an immutable program. Most coins die
with less than 0.05 SOL in their own-burn pool.

`distribute` accepts **no addresses from its caller**. Every destination is
derived from the mint or read from `route`. That, plus the absence of any other
instruction that moves lamports out of `collector`, `burn_pool` or
`charlie_pool`, is the whole guarantee.

**Events.** `distribute` emits `DistributeEvent { mint, l, toll, sol_burn,
own_burn, ops, ops_address, toll_bps }` and each crank emits
`BurnEvent { mint, lamports_in, tokens_burned, supply_after }`. Without them a
stranger must attribute bare lamport deltas out of three PDAs with nothing
saying which leg a transfer belonged to, and "recomputable" stops being true.

---

## 6. Coins the protocol refuses

**Trader Cashback coins are refused outright.** Cashback is chosen at launch and
locked on chain, and it routes 100% of the creator fee to traders. Not just the
toll: the SOL burn, the dev's own buy-and-burn and their ops wallet all receive
nothing, because the creator vault never fills. Enrolling one is worse than
useless — it spends the coin's single irreversible update on a split that can
never pay out, and leaves the dev with `admin_revoked` set and no second chance.

The flag is three-valued and must be handled as three:

```
cashback is True    refuse, and say why
cashback is False   proceed
cashback is None    the curve predates the field. Proceed only past an
                    explicit confirmation: absent is not off, and the dev is
                    the one person who knows whether creator fees have ever
                    actually arrived in their wallet.
```

`/verify` stays open to cashback coins. They get a verdict explaining where
their fee goes; they simply cannot enroll.

**Non-wSOL quote mints are refused.** pump can whitelist other quote mints, and
such a coin pays creator fees as SPL tokens into a shareholder's ATA. The
collector has no instruction that moves SPL tokens, so those fees would be
stranded permanently. Assert the quote mint at `init_route` rather than discover
this after the freeze.

---

## 7. Enrollment, in one signature

```
create_fee_sharing_config     only when the coin has none, which is ~95% of
                              fresh launches. admin becomes the dev, initial
                              shareholders become [dev, 10000].
                              A GRADUATED coin must also pass pool,
                              pump_amm_program and pump_amm_event_authority,
                              or it fails outright.
init_route                    the dev's three shares; creates the collector
update_fee_shares_v2          collector(mint) at 10000 bps; spends the one-shot
```

All three go in **one transaction**, measured. The dev signs once.

Refuse before a wallet opens when: the coin is a cashback coin; the quote mint
is not wSOL; `admin_revoked` is true (which now means the one update is spent);
or the connected wallet is not the config's admin. The mainnet simulation gate
stays as the backstop that catches everything else in pump's own words.

**`update_fee_shares_v2` flushes the vault to the OUTGOING split before
replacing it** — it CPIs into `distribute_creator_fees_v2` — so its remaining
accounts are the current shareholders, and anything accrued pays out under the
old split. For a coin enrolling straight after creation that means the dev,
which is correct, and the page should say it plainly.

---

## 8. The crank, which is a pipeline and not an instruction

```
if pool exists and pool.coin_creator != sharing_config:
        pump_amm::migrate_pool_coin_creator          permissionless
if pool exists:
        pump_amm::transfer_creator_fees_to_pump      permissionless, no floor,
                                                     no-op when empty
pump::distribute_creator_fees                        pays collector(mint)
distribute(mint)                                     ours
```

Skipping the AMM transfer is the difference between paying zero and paying
everything on a graduated coin: six coins measured 0 lamports distributed alone
and their full balances after the transfer, one of them 101.4 SOL. `err = None`
in both cases, which is why the crank gates on `distributable_fees` and never
on the absence of an error.

Read the quote mint from the pool rather than assuming it. One enrolled pool in
59 sampled had a `coin_creator` of the zero pubkey — a pool older than the field
— and pays nothing until the permissionless migration is called.

---

## 9. What the indexer publishes

* **Enrolled** is two checks now: the config pays `collector(mint)` 10000 bps,
  and the coin is not a cashback coin.
* **Collected, not distributed** is its own row: lamports in `collector`, and
  for a graduated coin, wSOL still sitting in the AMM vault ATA. Neither is
  burned and neither is paid.
* **Below the reserve is pending, not failed.**
* **Four figures**, each recomputable from the program's own events: SOL burned
  at the incinerator, $CHARLIE burned, the coin's own supply burned, and ops
  paid.
* **`version` is recorded alongside `admin_revoked`.** A config whose `version`
  changed after enrollment is a coin pump reset out from under us, and the
  indexer should be able to name it rather than discover it in a figure.

---

## 10. Deploy order

1. Generate the program keypair; publish the id.
2. Write the program. `TOLL_BPS` in code and in `charlie_pool`.
3. Deploy **upgradeable**, and run the whole pipeline in production against one
   live coin, including a graduated one.
4. Only then revoke upgrade authority, and publish the reproducible build (the
   image digest, the build invocation, the expected ELF hash) so the freeze
   means something to a stranger.
5. Regenerate every surface so the pages describe what is deployed.

This resolves the contradiction between this document's earlier draft and
`ARCHITECTURE.md`. Freezing before anyone enrolls would have shipped a permanent
bug on the graduated path, which was invisible until it was measured. Early
enrollers are enrolling into an upgradeable program, and the page says so in
those words.

---

## 11. What we may and may not claim

We may say the toll is unavoidable **by the dev**: they cannot reset, cannot
transfer authority, cannot revoke, and cannot update twice. All four measured.

We may not say "no questions asked" without qualification. pump's
`admin_set_creator_authority` can reset any config, re-arm the one-shot and
repoint the split, and pump can also rewrite `bonding_curve.creator`, toggle
cashback globally, divert a slice through buyback recipients, or deactivate fee
sharing entirely. None of that is reachable by a coin's owner, and all of it is
reachable by pump. The honest sentence is that the toll is unavoidable by the
dev and the protocol depends on pump the same way every pump coin does.

---

## 12. Still open

1. ~~**Our program crediting the incinerator directly** has never been
   simulated.~~ **Done, and it lands.** The program is written and deployed to
   devnet, and `distribute` credits the incinerator directly out of a
   collector it owns. Two things had to change to get there, both found by
   running it rather than by reading it:

   * a `system_instruction::transfer` CPI out of the collector fails with
     `ExternalAccountLamportSpend` — the system program will not debit an
     account it does not own, so a program moves lamports out of its own PDA
     by mutating the balances directly. That also removes the CPI from the
     guarantee.
   * `burn_pool` has to be created rent exempt at `init_route`. An own-burn
     leg is routinely smaller than the rent minimum (60,000 lamports against
     650,000 on the first run), and the runtime refuses any instruction that
     leaves an account holding lamports below its own minimum — so crediting
     an uncreated burn pool failed the whole distribution and took the toll
     and the SOL burn down with it. The same reasoning applies to
     `ops_address`, which this program cannot make rent exempt because it
     does not own it: that share waits in the collector instead of failing
     the round.

   `/flywheel` publishes the run. It is devnet, and the fee *arriving* is a
   transfer rather than pump, which the page says in its first paragraph.
2. **The pump-can-reset result rests on one coin.** An RPC 429 ended the second.
3. **`6019` versus `3005`** on truncated optional AMM accounts is inferred.
4. **Simulation against live state for everything pump does**, and **landed
   transactions on devnet for everything our program does.** The devnet run
   is signatures, not simulations: the split, the direct incinerator credit,
   and a `distribute` called by a wallet that is neither admin nor ops. The
   three refusals on that page are simulated deliberately — a transaction
   that must fail should not be paid for.
5. **The real shareholder cap is unknown.** `6011 TooManyShareholders` carries
   the message `"format"`, so the IDL never states the number; the SDK says 10
   and `indexer/enroll.py` says 8 with a comment claiming parity with
   `indexer/pump.py`'s 64, which is false. Under the collector shape we always
   write exactly one shareholder, so this only affects the reading path and the
   old multi-shareholder page.
