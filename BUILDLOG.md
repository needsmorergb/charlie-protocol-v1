# Build log

Charlie Protocol is built in public. This file is the durable half; the posts
from [@CharlieSlugSOL](https://x.com/CharlieSlugSOL) are the short half.

Entries are append-only. Corrections get a new entry, not an edit — a protocol
about verifiable claims should not quietly rewrite its own record.

---

## 2026-08-29 — the spec goes public before the code exists

The specification has existed for a day. The code that implements it does not
exist at all. Publishing at that ratio is the point: the invariants can be
argued with before anything depends on them.

**What is in this repository.** A spec, a system design, and this log. No
program, no indexer, no site. The status table in the README says so in those
words, because a project whose product is "every number ships with a check that
can fail" cannot open by overstating itself.

**What already runs, elsewhere.** A burn watcher for $CHARLIE, live since
2026-08-23, tracking every SOL inflow to the fee address. It reconciles
`opening + Σ recorded == getBalance` every pass and refuses to post when that
identity breaks. It predates the protocol and implements one leg of it. Roughly
3,500 lines, standard library only — base58, ed25519, PDA derivation and
transaction building are hand-rolled, because `solders` and `PyNaCl` are a
fight on Windows.

**Three things we are not going to pretend about:**

1. **A SOL burn is a lock that can be proven.** Solana has no instruction that reduces SOL supply.
   Every burn dashboard that says otherwise is wrong, and so were we until we
   went looking for the instruction and found it does not exist.

2. **$CHARLIE cannot enroll in its own protocol.** Its sharing config is
   `admin_revoked` — permanent, single shareholder, vanity address. Only pump
   can reset it. The reference implementation is the coin the protocol helps
   least.

3. **BOOST already did the only real burn $CHARLIE has ever had.** At migration
   on 2026-08-21, pump's boost vault took 17.584506 SOL and ran 29
   `boost_buy_and_burn` cranks over 341 seconds, destroying 43,575,480 tokens.
   That is all but ~34,700 of every $CHARLIE ever burned. It was over in under
   six minutes, it ran on pump's key, and our own watcher could not see it —
   it counts native SOL inflows, and this was an SPL burn on the AMM side.
   A watcher that misses the largest event in the coin's history is a lesson,
   not a footnote.

**Next.** The indexer, because it is the part that can be wrong in public and
therefore the part worth building first. Read a sharing config, emit
`{ sol_burn, burn, paid }` in bps, store the observation append-only including the
failures.

**Open, unresolved.** Whether pump will crank a funded boost vault on a
cadence. Permissionless funding is proven; `boost_buy_and_burn` requires pump's
boost authority to sign. Without an answer, the BURN leg has to run through our
own program.

---

## 2026-08-29 — the indexer runs, and the first check it ran failed

The indexer reads a pump sharing config, attributes every shareholder to
a leg, recomputes what can be recomputed, and appends the result — pass or
fail — to a JSONL log. Standard library only, 36 offline tests, no install
step. Pointed at $CHARLIE it confirms the config exactly as described here
yesterday: `admin_revoked`, one shareholder, `burn111…111` at 10000 bps.

Then it failed a check on our own coin.

**`burn111…111` is not program-derived.** It is a vanity address, not the PDA
§3 requires. Verified three ways before believing it: PDAs decompress one way,
ordinary account addresses decompress the other, and random 32-byte values split
about 49/51 — which is the number the maths predicts, so the derivation test is
right and the address really is an ordinary one.

PROTOCOL.md §3 grandfathers that address, but only for *attribution* — the
`==` invariant degrading to `≤` because the vault is shared. This is a second,
separate weakness the spec did not name: the vault does not meet the derivation
standard. Its standing rests on convention, which is the exact thing §3 was
written to require an alternative to. So `SOL_BURN_UNSPENDABLE` fails, and by the
silence rule the protocol may not publish a SOL burn total for $CHARLIE.
178.734302038 SOL sits there as of today and the indexer will report the balance
as an observation while refusing to call it a burn.

By way of contrast, `1nc1nerator11111111111111111111111111111111` **is**
program-derived. A burn address that meets the standard was always possible.
Ours is not one.

> **Retracted, 2026-09-04.** The entry above is left as written because this
> is a log, and the reasoning in it was real. The conclusion was wrong. The
> standard it applied -- program derivation, or the claim is refused --
> graded every coin against a protocol none of them had joined, and printed a
> red FAIL on a coin burning to a burn address for not using a program that
> does not exist. A burn to `burn111...111` is a burn: SOL that reaches it is
> out of circulation and does not come back, which is the standing every burn
> address has always had, and it is the question `SOL_BURN_UNSPENDABLE` now
> asks. It passes for $CHARLIE. The genuine weakness the entry found stands,
> and is a different one: the address is shared, so inflows cannot be
> attributed per coin, which is why it carries `<=` rather than `==`. See
> PROTOCOL.md sec.1.

**`UNCHECKED` blocks publication as hard as `FAIL`.** Four of the seven checks
cannot be computed yet — inflows are not recorded per signature and burn events
are not recorded at all. The tempting shortcut is to mark those green, or
silent, and publish the figures anyway. They are marked `UNCHECKED` and they
withhold their figures, so today the indexer will publish a coin's split and
nothing else, naming the check that stopped each of the other three. "We do not
know whether this number is right" and "this number is wrong" read identically
to someone downstream of the post.

**A new invariant, found by building: `BURN_IRREVERSIBLE`.** A live mint
authority can reissue every token a crank ever burned. "Permanently destroyed"
is then false regardless of how honest the burn arithmetic is. It is not in
PROTOCOL.md §4; it should be. $CHARLIE passes it — mint and freeze authority
are both revoked.

**And an arithmetic discrepancy we are not going to smooth over.** $CHARLIE's
supply reads 956,384,474.035955 today. Against pump's standard 1,000,000,000
that is 43,615,525.96 destroyed. Yesterday's entry accounted for
43,575,480 + ~34,700 ≈ 43,610,180. About 5,346 tokens are unexplained. The gap
is small and the "~34,700" was approximate, so it is probably nothing — but
"probably nothing" is precisely why `BURN_SUPPLY` is `UNCHECKED` rather than
green. Nothing in the system currently records which burns produced that
supply, and a supply reading alone cannot tell you.

**Next.** Recording inflows per signature, which turns `SOL_BURN_BALANCE` and
`OPS_ROUTED` from `UNCHECKED` into checks that can actually fail. Then burn
events, which does the same for `BURN_SUPPLY`.

**Open, unresolved.** Whether the spec should let a grandfathered on-curve
address ever carry a SOL burn total, or whether $CHARLIE's own figure stays
unpublishable until pump resets the config. The code currently says
unpublishable, which is the harder answer and probably the right one.

---

## 2026-09-13 — the deploy gate, priced

Phase 5 has been described as "funding-gated and closed" since it was written
down, on every surface, without once saying how high the gate is. A project
that refuses unbacked figures from everyone else does not get to publish
"funding-gated" and leave the amount to the reader's imagination. So here is
the number, with the method attached.

**0.943958 SOL net. 1.415504 SOL to have in the wallet on the day.**

| | lamports | SOL |
|---|---|---|
| ProgramData rent (`2 × size + 45` = 185,437 bytes) | 942,670,200 | 0.942670 |
| Program account rent (36 bytes) | 833,120 | 0.000833 |
| Write-chunk fees (91 tx × 5,000) | 455,000 | 0.000455 |
| **Net cost** | **943,958,320** | **0.943958** |
| Buffer account, reclaimed after the deploy lands | 471,545,920 | 0.471546 |
| **Peak balance required** | **1,415,504,240** | **1.415504** |

The buffer is float rather than cost: `solana program deploy` writes the ELF
into a buffer account first, and closing it returns the rent. It still has to
be in the wallet before the deploy starts, which is why the peak is what the
wallet needs and the net is what the deploy consumes. Neither figure includes
a working balance for the crank, which is a separate ongoing cost.

**Method, so a reader can redo it.** The program was rebuilt from the current
source with `cargo-build-sbf 4.1.0` / platform-tools v1.54 / cargo 1.97.1,
producing 92,696 bytes (sha256 `9f778b20c5975c58…`). The rent figures are live
reads of mainnet's own `getMinimumBalanceForRentExemption` at that size, not a
constant copied from documentation. The `2 × size + 45` allocation is what the
upgradeable loader reserves so a later upgrade can grow the program without
reallocating.

**A note on the build, because it is the interesting part.** The committed
artifact was stale: built 2026-09-12 07:40, while `src/lib.rs` was last
modified at 12:02 the same day, after the commit that landed the fee split.
Pricing a stale binary would have been the same error as publishing an
unchecked figure. The rebuild produced a byte-identical artifact — 92,696
bytes, unchanged — so the source change did not alter compiled output and the
number holds. It was correct by luck before and is correct by verification now.
The distinction is the whole point of this repository.

**What this does not say.** Nothing here says the gate is open, or names a date
for it. `/phases` reads phase 5 as GATED and continues to, because being able
to state a price is not the same as having paid it.

---

## 2026-12-02 — the log catches up

The entry above is the last one this file got, and a lot shipped after it.
This entry fills the gap. Every date in it comes from the repository's own
history, and the numbers in brackets are the pull requests.

**A correction first.** The 2026-09-13 entry says phase 5 is
"funding-gated" and that `/phases` reads it as GATED. Both stopped being true
on 2026-09-17 (#22): phase 5 is *held, not blocked*, and `/phases` says so.
The program is still not deployed to mainnet, and the price above has not
been re-measured since. The same change stopped grading coins against a
protocol they never joined: a coin that never enrolled reads not-applicable,
not FAIL.

**The fee, in one wording.** On 2026-09-14 the protocol's fee was fixed in
the copy as 0.25% of each transaction, on every surface.

**Two doors, 2026-09-17.** `/launch` (#21) creates a pump coin and sets its
split; `/enroll` (#20) sets the split on a coin that already exists. A launch
is two transactions and two wallet approvals, because create, split and dev
buy together measured 1,260 bytes against Solana's 1,232-byte limit. Launched
coins get a mint address ending in `1nc1n`, ground on a GPU in advance. A
rehearsal launch the same day found the scheduled payout crank, set to run
every hour, really runs every five to six hours on GitHub's scheduler, so a
new coin's first payout is run by hand.

**Both doors, the same legs, 2026-09-21** (#40, #41). A split set on
`/enroll` must carry the same rows as one set on `/launch`: the protocol row,
the incinerator, and the shared buyback treasury. A coin missing one is not
enrolled, and reads that way rather than FAIL.

**LaunchLab, 2026-09-20 to 09-21** (#33 to #39). The Raydium LaunchLab rail
ships as a platform configuration with no program of ours; the dedicated
program was dropped and kept as a costed design. A setup tool, a platform-fee
claim and a scheduled keeper are built and simulated. None of it is switched
on.

**USDC pairs, parked, 2026-09-21** (#37). Adoption measured close to zero, so
enrollment stays SOL-paired.

**Tags on X, 2026-09-22 to 09-25** (#43 to #61). A post that tags
[@CharlieSlugSOL](https://x.com/CharlieSlugSOL) can launch a coin. The first
one, $SLIME, launched on 2026-09-23. The reply links the coin's page rather
than its address, and the requester signs in with X at `/claim` to collect
the coin's fees.

**Coin pages, 2026-09-23 to 09-24** (#50 to #52, #59). Every coin has one
page at `/coin/<mint>`. `/coins` lists enrolled coins live, read off the
chain rather than from a fixed list, and any holder can build a buy from a
coin's page and sign it in their own wallet.

**Open.** Phase 5 is still held. The LaunchLab rail is still off.
