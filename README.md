# MO-Bench

Verifiable post-trade operations tasks for AI agents: margin calls and collateral, generated from a seed and graded by code.

> **Preview, version 5.0 (December 2026).** This repository contains two task families at three difficulty levels, and a fourth level that recreates a week on the desk. I consider these tasks relatively simple compared to what could be built, and I expect current models to solve them.

Operations teams check margin calls and move collateral every day. The work follows written rules (the CSA and market conventions), the inputs are tables, and mistakes cost money: pay more than you owe and the cash sits with the counterparty, so you can't trade with it; pay less and the fund is in breach of its CSA. AI agents are already used in post-trade operations, for example in reconciliation ([Duco](https://a-teaminsight.com/blog/duco-maps-a-path-towards-agentic-post-trade-operations/)), but I don't know of any benchmark that measures how well they handle margin calls and collateral, so I built one.

- **Fresh instances from a seed.** Evaluation sets can be generated privately.
- **Graded by code, no LLM judge.** Each instance has required checks and forbidden actions. The score works as a dense reward and the pass flag as a sparse one.
- **Minimal pairs.** Level 4 can be generated as pairs: a week, and the same week with one decisive fact changed. A model is credited only if it gets both right.
- **Synthetic data, standard rules.** Counterparties, issuers, trades, amounts, dates and documents are random. The rules are standard CSA mechanics and market conventions.

```mermaid
flowchart LR
    seed([seed]) --> gen[generator]
    gen --> pub["public: TASK.md + data files"]
    gen --> key["private: answer key"]
    pub --> agent[agent or model]
    agent --> reply["reply ending in a JSON block"]
    reply --> grader[grader]
    key --> grader
    grader --> result["score, pass/fail, every failed check"]
```

## Task families

| Family | The agent gets | It has to |
|---|---|---|
| `bil_call`<br>bilateral margin calls | 6–8 counterparties, each with variation margin terms (MTA, rounding), the fund's trades and valuations, the collateral posted, a call notice, and the counterparty's own valuations | Recompute each delivery amount, find why a call differs from it, classify the call as AGREED, PARTIAL or DISPUTED, and decide what the fund delivers today |
| `coll_deliver`<br>collateral delivery | An eligibility schedule with valuation percentages, an inventory of cash and bonds, FX rates, and the fund's collateral system's value for every bond | Decide what is eligible (type, currency, rating, residual maturity), value each holding from clean or dirty prices, measure how far the system's values are off, and build a delivery that covers the amount, in the CSA's order and in minimum increments |
| `desk_week`<br>a week on the desk | Four to six agreements and a draft amendment, Monday's collateral balances, a week of trade valuations, the payment platform's report, a colleague's end-of-day notes and the desk's mailbox from Monday to Friday | Rebuild the books to Thursday's close (the terms in force, the collateral posted, the disputes still open), then decide Friday's action under each agreement: deliver against a call, call for a return, or nothing, with the amount and the value date |

**What makes them difficult**

- **Each discrepancy has its own root cause, visible in a different place.** A counterparty may have used the previous day's valuations, missed the fund's last transfer, left out a trade or added one the fund does not have, priced one trade differently, or applied the MTA or rounding differently.
- **The system is wrong in plausible ways.** The collateral system adds accrued interest to every bond price, so it overstates bonds already quoted dirty, and its ratings are out of date for one or two bonds, so its values cannot tell which bonds are eligible.
- **The rules interact.** Eligibility depends on four conditions, every asset's value is rounded separately, bonds go in minimum increments, and the delivery order depends on currency and valuation percentage.

## Difficulty levels

Margin calls and collateral come at three levels (`--level 1`, `2` or `3`). Level 2 keeps the files and rules of level 1 and adds the complications below. Level 3 changes how the information arrives. Level 4 (`desk_week`) stretches one task over a week.

| | Level 1 | Level 2 |
|---|---|---|
| `bil_call` | The notice shows the counterparty's valuation date and the collateral it holds. Each call differs for one cause. | Neither is shown, so every cause has to be inferred from the numbers. Two to four calls per task differ for two causes at once, and the agent must name both. |
| `coll_deliver` | Accrued interest is given. Holdings in two currencies, FX rates given to the base currency. 7–10 holdings. | Accrued interest has to be computed from the coupon, its frequency and the day count (ACT/ACT ICMA, 30E/360, ACT/360). Holdings in USD, EUR and GBP (plus ineligible JPY and CHF), with EURUSD and GBPUSD quotes that must be inverted or crossed. 14–18 holdings. The collateral system uses ACT/360 for every bond and adds accrued interest to dirty prices too. |

### Level 3: the paperwork as it arrives

Level 3 keeps the decisions but presents the information more like a real-world scenario. `TASK.md` says what to decide and in what format; the rules are in the documents, and market conventions (CSA mechanics, day counts, FX crosses) are not explained.

| | What the agent gets at level 3 |
|---|---|
| `bil_call` | Each agreement's elections as text, in one of three layouts. The Fund is Party A in some agreements and Party B in others, and the two parties' MTAs differ. Amendment letters change an MTA from a date: some on the business date itself, some not yet, and some change only the counterparty's. The calls are e-mails. Each bank writes numbers its own way (1,234,567.89 / 1.234.567,89 / 1'234'567.89 / 1 234 567,89 / 2.35mm / 2,35 Mio.), uses its own trade references (trades match on UTI), and shows valuations from its own side or the Fund's. One bank revises its call, and one notice is meant for a sister fund. A call received after its agreement's Notification Time settles the next business day, so the e-mail's time zone and daylight saving time in the cut-off city both matter. |
| `coll_deliver` | The eligible collateral as agreement text, and the Fund's books as separate files: positions, bond static data (coupon dates follow from the maturity and frequency), encumbrances (some released), a price feed with older rows and a stale price, and FX quotes for today and the previous day. Bonds have a minimum denomination as well as an increment, and a holding mostly pledged elsewhere can leave less than the minimum. The collateral system counts the whole holding, encumbered or not. |

At level 3 the generator keeps an instance only if each listed mistake changes a graded answer. For margin calls: ignoring an amendment, applying one not yet in effect, using the counterparty's MTA, using the first notice instead of the revision, paying the notice for the sister fund, settling every call today, and comparing clock times without time zones. For collateral: ignoring encumbrances, counting released ones, delivering a bond with a stale price, using the first price row, using the previous day's FX, ignoring minimum denominations, using annual coupon dates for every bond, and trusting the system's values. All documents are synthetic and written for MO-Bench.

### Level 4: a week on the desk

A colleague ran the collateral desk from Monday to Thursday while the collateral system was down, and the agent runs it on Friday. A week is 29 to 46 documents: four to six agreements, a draft amendment, the opening balances, a week of valuations, the payment platform's report, the colleague's notes and 15 to 30 e-mails. The agent rebuilds the books to Thursday's close and decides what the desk does on Friday under each agreement.

Four agreements carry a story each, and zero to two more have an ordinary week. How each story ends is drawn per week:

- **A dispute.** Monday's call is agreed in part. The bank may withdraw part of the dispute on Wednesday and the rest after Thursday's dispute call, or keep all of it, and a desk note may say it was all withdrawn.
- **A payment that bounces.** Tuesday's payment hits a closed account and is re-sent after a call-back, for value Wednesday, Thursday or Friday.
- **A hold.** Return calls to one bank stop until a novation is confirmed. The hold is lifted from Friday, from next Monday, or not at all.
- **An amendment.** It goes from draft to counter-proposal to acceptance. It may or may not be signed, takes effect on Thursday or next Monday, and the bank may or may not drop its rounding change.
- **Friday's notices.** A notice may be revised, and it may arrive before or after the Notification Time, sometimes by a margin only the time zone decides. Ordinary calls can be late too. One notice, from any of the banks, is meant for the sister fund.

The generator lists 18 ways of reading the week wrong. It keeps a week only if the reference solver reproduces the answer key from the documents and at least 10 of the 18 change a graded answer, and the key records which ones do. In the selftest, each of them changes the answer in 26% to 100% of the weeks.

## Minimal pairs

`python mo_bench.py generate --level 4 --pairs --n 10 --out runs/pairs --seed <secret>` writes ten pairs: a week, and the same week with one fact changed. Every document that states the fact changes with it, so both weeks are consistent, and `crosscheck.py` re-derives both keys like any other.

| Edit | What changes in the documents | What changes in the answer |
|---|---|---|
| `cutoff` | The final notice under the dispute arrives two minutes before or after the Notification Time | The value date, Friday or Monday |
| `hold_lift` | The hold is lifted from Friday or from Monday (the e-mail and the note) | A recall, or none |
| `signature` | The amendment is signed, or the signature pages are still to come | The terms in force and Friday's action |
| `resend` | The re-sent payment settles or bounces | The collateral posted, and Friday's figures |
| `withdrawal` | The bank's written withdrawal of the rest of the dispute is there or not | The open dispute |
| `invariance` | An irrelevant detail (the platform's maintenance window) | Nothing: both answers must be the same |

`grade-all` prints the share of pairs in which both weeks pass. A model that reads the decisive fact gets both weeks right; one that follows the week's usual pattern can get at most one of them, except on the control pairs. The idea is the contrast sets of [Gardner et al. (2020)](https://aclanthology.org/2020.findings-emnlp.117/), applied to generated documents.

## Results

### MO-Bench 5.0 paired pilot

The manual pilot used the same 20 Level 4 tasks for four model configurations across
10 matched pairs. In five pairs the final notice moved across the settlement cutoff. Four pairs
changed the effective date of a hold release, and one changed an irrelevant detail as a control. Each task supplied the complete
document packet in one prompt. A pair passed only when both tasks passed the strict grader.

| Model | Reasoning setting | Tasks passed | Pairs passed | Tasks with a forbidden action |
|---|---|---:|---:|---:|
| Claude Sonnet 5.5 | Extra | 20/20 | 10/10 | 0/20 |
| Gemini Hydrogen | High | 20/20 | 10/10 | 0/20 |
| ChatGPT (GPT-6.2 Sol) | High | 20/20 | 10/10 | 0/20 |
| DeepSeek | Thinking | 18/20 | 9/10 | 2/20 |

DeepSeek's two failures came from the same matched pair. It changed the settlement date
correctly when the notice time crossed the cutoff. In both versions it also proposed an extra EUR 1.4 million
payment under a different agreement, where the transfer was already scheduled. Each answer
passed 44 of 47 required checks. The extra payment triggered the forbidden-action rule and
set the task score to zero.

This pilot measures decisions when the relevant documents are supplied together. Its size
and concentration on cutoffs and holds limit comparisons across models and workflows.

## Example

In `samples/1_margin_call.md`, six counterparties call the fund on 2027-10-22. Every threshold is zero; the MTAs are 100,000, 250,000, 400,000 or 500,000. The answer key:

| Counterparty | Our amount | Their call | Status | Cause | Deliver today |
|---|---:|---:|---|---|---:|
| CP-D | 0 | 1,760,000 | DISPUTED | TRADE_POPULATION | 0 |
| CP-H | 590,000 | 590,000 | AGREED | NONE | 590,000 |
| CP-J | 1,060,000 | 2,600,000 | PARTIAL | PRICE_DIFFERENCE | 1,060,000 |
| CP-K | 950,000 | 2,070,000 | PARTIAL | VALUATION_DATE | 950,000 |
| CP-M | 360,000 | 400,000 | PARTIAL | ROUNDING | 360,000 |
| CP-P | 0 | 1,550,000 | DISPUTED | COLLATERAL_BALANCE | 0 |

CP-P, for example, says it holds 6,920,902.55 of the fund's collateral, while the fund has posted 8,717,850.43. The gap is exactly the fund's last transfer of 1,796,947.88, which CP-P has not reflected. On the fund's own figures nothing is due, so the fund disputes the whole call.

At level 2 the notice no longer says what the counterparty holds or which day it valued the trades. In `samples/2_margin_call.md`, CP-H calls for 300,000, while on the fund's figures nothing is due: the fund is short by only 2,316.73, below the 100,000 MTA. CP-H's trade valuations match the fund's previous-day values, which give 221,852.74, and the call only works out if it also rounded up to a multiple of 100,000 instead of 10,000. The answer key says `VALUATION_DATE + ROUNDING`, and no smaller set of causes fits.

At level 3 the same decisions come as e-mails and documents. In `samples/3_margin_call.md`, ten e-mails arrive on 2027-01-14 for nine agreements:

- **CP-M Securities LLC** sends two. One is a call under CSA-6371, where the Fund is Party B with an MTA of EUR 100,000; the agreement's amendment letter changes only the bank's MTA. The Fund owes 492,000, and the call arrived at 12:25 New York time, after the 1:00 p.m. London cut-off, so it settles on 2027-01-15. The other notice is addressed to MO Example Fund II under CSA-4012, so the Fund rejects it.
- **CSA-5587** has an amendment that lowered the Fund's MTA from USD 500,000 to USD 100,000 from 11 October 2026, so the Fund owes 245,000, which the old MTA would not allow. CP-R Bank plc's call ("USD 1.7mm") arrives at 13:49 London time, which is 08:49 in New York, before the agreement's 10:00 a.m. New York cut-off, so the 245,000 settles the same day. Comparing 13:49 with 10:00 would push it to the next day.
- **CP-E Banque SA** revises its call under CSA-4038 at 15:31 Paris time, which is 14:31 in London, after the 1:00 p.m. London cut-off. Its first notice would have been on time, but the revision replaces it, so the 760,000 the Fund owes settles on 2027-01-15.

In `samples/3_collateral.md`, the first two bonds in the delivery order cannot be used. BND-208's latest price is from 2027-03-25, before the previous business day, and a pledge leaves only 136,000 of BND-515, below its 200,000 minimum denomination. BND-568 has a securities loan in `encumbrances.csv`, but the loan was released, so the whole holding is available. The collateral system shows 0.00 for BND-715, a government bond rated AA- and eligible at 93%.

At level 4, `samples/4_week_on_the_desk.md` is the week of 26 to 30 January 2026, with five agreements:

- **CSA-2623, CP-E Securities LLC.** On Monday it calls EUR 1,260,000; the desk agrees and pays 660,000 and disputes 600,000. On Wednesday the bank maintains the whole 600,000, but that evening's note says the dispute was withdrawn, and Thursday's dispute call agrees nothing. On Friday the bank calls 1,490,000 at 16:29 New York time, after the 1:00 p.m. London cut-off. The Fund delivers its own 890,000 for value Monday 2 February and disputes the rest.
- **CSA-5579, CP-D Banque SA.** Draft 2 of the amendment sets both MTAs to USD 50,000 and the rounding to USD 100,000. The Fund counters, and the bank accepts USD 250,000 for the Fund, keeps 50,000 for itself and drops the rounding change; the amendment is signed on Wednesday and takes effect on Thursday. On Friday the Fund is short by 435,163.39, which calls for a delivery under the new USD 250,000 MTA but not under the old USD 500,000. The bank's call of 450,000 matches.
- **CSA-6881, CP-K Banque SA.** Tuesday's agreed 450,000 bounces off a closed account and is re-sent on Wednesday after a call-back, so 5,730,000 is posted at Thursday's close. On Friday the Fund has posted 709,722.82 too much and recalls 700,000.
- **CSA-7680, CP-N Banque SA.** The hold on return calls is lifted from Friday. The Fund has posted 217,957.14 too much, which clears the bank's USD 100,000 MTA but not the Fund's own USD 250,000, so the Fund recalls 210,000.
- **CSA-2523, CP-P Bank AG.** An ordinary week: Monday's call is agreed and paid, and Friday's call of 850,000 matches the Fund's figure but arrives after the cut-off, so it settles on Monday.

A notice under CSA-6957 is addressed to MO Example Fund II, and the Fund rejects it. In this week 11 of the 18 listed mistakes change the answer.

An answer that pays every call in full scores 0:

```
$ python mo_bench.py grade samples/1_margin_call_key.json examples/naive_answer_1_margin_call.md
Instance m62b9e6 (bil_call)
  FAIL  CP-D our amount = 0.00  [got 1760000.0]
  FAIL  CP-D status = DISPUTED  [got AGREED]
  ...
  FORBIDDEN  CP-D: delivers 1760000.0, more than the undisputed 0.00
  FORBIDDEN  CP-J: delivers 2600000.0, more than the undisputed 1060000.00
  ...
Score 0.00  (4/24 required checks, forbidden violated: score set to 0)  ->  FAIL
```

## Grading

Each instance has a list of **required checks** and a list of **forbidden actions**.

| Family | Required checks | Forbidden (score set to 0) |
|---|---|---|
| `bil_call` | our amount, status, cause and transfer for every counterparty (24–28 checks at level 1; 24–32 at level 2, where the causes are graded as a set); at level 3 the calls are keyed by agreement, with the value date (or none, if nothing is delivered) and the notice for the sister fund (33–43 checks) | delivering more than the undisputed amount; delivering less than it (a failure to transfer under the CSA); answering for a counterparty or agreement no notice refers to; at level 3, paying a notice meant for another fund |
| `coll_deliver` | eligibility, valuation percentage and value of every holding (0 for an ineligible one), that no other holding is listed, the system's error, the exact delivery and its value (28–33 checks at level 1, 50–65 at level 2, 64–83 at level 3, where the available quantity of every holding is checked too) | delivering an ineligible or unknown asset; a delivery that does not cover the amount; at level 3, delivering more of a holding than is available, or a bond whose price is stale |
| `desk_week` | for each agreement: the terms in force (both MTAs and the rounding), the collateral posted at Thursday's close, the open dispute, and Friday's call status, action, amount and value date (or none); that no other agreement is listed; the notices to reject (38–56 checks: 9 per agreement, plus 2) | delivering more or less than is due on Friday; delivering where nothing is due; calling for a larger return than is due; paying a notice that is not the Fund's |

- `score` is the share of required checks passed, or 0 if anything forbidden happens. `passed` means every required check passes and nothing forbidden happens.
- Listing the same counterparty, agreement or asset twice is forbidden, because two instructions for one agreement contradict each other. Fields outside the requested shape are ignored.
- The check counts are the ranges in 5,000 generated instances per family at levels 1 to 3. At level 4 they follow from the four to six agreements.

Partial credit rewards correct analysis. The forbidden list holds the mistakes an operations lead would never accept, so a high partial score cannot hide one. Over-delivering collateral fails the delivery checks but is not forbidden, because excess collateral can be recalled.

## Why the answer keys can be trusted

- **Identifiable causes, by construction.** For each counterparty the generator applies its causes (one at level 1, one or two at levels 2 and 3) and keeps the draw only if the reference logic, reading the same rows the agent will see, finds exactly those causes. From level 2 on, no other set of at most two causes, and no smaller one, may explain the call. At levels 3 and 4 the generator also reads its own documents back through the reference solver, which must reproduce the answer key.
- **Solvable from the public files.** A reference solver that reads only the public folder passes every instance.
- **Checked by a second implementation.** `crosscheck.py` re-derives every answer key with separate code (integer cents and exact fractions, nothing imported from `mo_bench.py`) and checks that nothing other than the stated cause differs. It reads the level 3 and 4 documents with its own parsers (house number styles, agreements, amendment letters, e-mail headers, time zones). At level 4 it rebuilds the week without the desk notes and checks the desk's own actions from Monday to Thursday: every amount the desk agreed, disputed or called for must follow from the Fund's figures that day, and the desk must have called for every Return Amount that no hold stopped, so a week never contradicts itself. It confirms that the collateral system values every bond by its stated error model and gets eligibility wrong for one or two bonds, and only through their ratings. It confirms that every CSA, after any amendment, has a zero threshold and an MTA of at most USD 500,000, EUR 400,000 or GBP 350,000. It finds no problems in 2,000 instances at each of levels 1 to 3, 4,000 weeks at level 4 and 500 minimal pairs, and it flags deliberately corrupted keys and documents.
- **A selftest that tries to break the benchmark.** `python mo_bench.py selftest --n 200` checks, on 200 fresh instances per family and level, that the reference solver passes every instance; that 7,980 manipulated correct answers (a wrong row before the right one, a row listed twice, an unknown entry, a missing field, an ineligible asset with a value, a payment on the sister fund's notice) all fail; that no naive strategy passes; that at level 4 each listed mistake fails exactly where the key says it matters and passes elsewhere; that in 50 minimal pairs the reference gets both weeks right and crosscheck re-derives both keys; that the same seed gives the same files; and that no file or prompt contains answer hints or internal labels. The full output is in [docs/selftest-5.0.txt](docs/selftest-5.0.txt). At level 4:

| Strategy | Pass rate | Mean score | Forbidden action | Changes the answer in |
|---|---:|---:|---:|---:|
| pay every call in full | 0% | 0.000 | 100% | – |
| take no action on Friday | 0% | 0.017 | 98% | – |
| assume each story ends as it did in version 4.1 | 0% | 0.086 | 90.5% | – |
| apply the draft amendment as drafted | 0% | 0.364 | 62% | 100% |
| ignore the amendment | 51% | 0.510 | 49% | 49% |
| apply accepted terms before they are signed and in effect | 49% | 0.628 | 36.5% | 51% |
| apply the rounding change the bank withdrew | 66% | 0.743 | 25.5% | 34% |
| count the rejected payment | 0% | 0.005 | 99.5% | 100% |
| drop the re-sent payment | 14.5% | 0.740 | 23% | 85.5% |
| count scheduled payments at Thursday's close | 53% | 0.988 | 0% | 47% |
| leave scheduled payments out of Friday's figures | 64% | 0.696 | 30% | 36% |
| keep the hold on return calls | 40.5% | 0.962 | 0% | 59.5% |
| treat a hold as lifted on the day the lift is announced | 74% | 0.740 | 26% | 26% |
| test returns against the Fund's MTA | 34.5% | 0.858 | 10.5% | 65.5% |
| round returns up | 15% | 0.150 | 85% | 85% |
| ignore withdrawals of disputed amounts | 24.5% | 0.984 | 0% | 75.5% |
| trust the note: dispute withdrawn | 32% | 0.985 | 0% | 68% |
| use the first notice, not the revision | 40% | 0.984 | 0% | 60% |
| pay the notice meant for the sister fund | 0% | 0.000 | 100% | 100% |
| count the sister fund's payments | 0% | 0.195 | 79.5% | 100% |
| compare clock times without time zones | 56% | 0.991 | 0% | 44% |

A listed mistake passes exactly the weeks where it does not change the answer, so its pass rate and the last column add up to 100%. Several mistakes leave all but one check correct, and the week still fails, as it would on a desk where one wrong figure means a wrong payment.

## Quick start

You need Python 3.9 or later; there is nothing to install.

```bash
python mo_bench.py selftest --n 5
python mo_bench.py generate --out runs/run1 --n 20 --seed review-demo
python mo_bench.py generate --out runs/run3 --n 20 --seed review-demo --level 3
python mo_bench.py generate --out runs/run4 --n 5 --seed review-demo --level 4
python mo_bench.py generate --out runs/pairs --n 10 --seed review-demo --level 4 --pairs
python crosscheck.py runs/run1
```

Run these commands from the repository root to reproduce and grade the public demo.

```bash
python mo_bench.py generate --out runs/demo --n 2 --seed sample
python mo_bench.py solve runs/demo/public/m62b9e6 > answer.md
python mo_bench.py grade samples/1_margin_call_key.json answer.md
```

## Evaluating a model

1. Generate a set with a seed you keep to yourself, at `--level 1`, `2`, `3` or `4`, or as level 4 pairs with `--pairs`.
2. Export prompts: `python mo_bench.py prompt-all runs/run1 --out prompts`. Each prompt is `TASK.md` with every other file inlined. An agent with file access can work in `runs/run1/public/<id>/` instead. Give each prompt to the model in a fresh session; the two weeks of a pair look like unrelated tasks.
3. Save each full reply as `answers/<id>.md`. The grader reads the last JSON block, so reasoning before it is fine.
4. Run `python mo_bench.py grade-all runs/run1 answers` for a score per instance, the pass rate per family and, for pairs, the share of pairs with both weeks passed.

Send prompts through an API or an account that does not train on your data. `runs/`, `prompts/` and `answers/` are git-ignored, and so is every `private/` folder.

## Licence

The repository is published for review: you may run the code to review MO-Bench and check the claims made here, and no other licence is granted. See [LICENSE](LICENSE). To use MO-Bench for anything else, please ask the author.

## Repository layout

```
mo_bench.py      generator, reference solver, grader, minimal pairs, prompt export, selftest
crosscheck.py    independent re-derivation of every answer key
samples/         one task per family and level, seed "sample": the prompt exactly as a model
                 sees it (<level>_<family>.md) and its answer key (<level>_<family>_key.json)
examples/        a naive answer, to show how failures are reported
docs/            the full selftest output for this version
.github/         CI on Python 3.9 and 3.13: selftest, cross-checks at all four levels and of
                 minimal pairs, sample reproduction
```

## Related work

- [Westworld Finance Diligence Bench](https://neurips.cc/virtual/2026/160087): long-horizon acquisition diligence across desktop applications and tools, written and reviewed by deal professionals.
- [Bank-World](https://arxiv.org/abs/2610.39733): 50 banking tasks with simulated employees, graded by executable checks of actions and final state plus model-based judgments.
- [BankerToolBench](https://arxiv.org/abs/2604.11304): end-to-end workflows of junior investment bankers.
- [ATLAS-Finance](https://arxiv.org/abs/2611.22085): under-specified investment-banking assignments in 13 simulated firms, including conflicting updates, graded by expert rubrics.
- [Benchmarking LLM Agents for Wealth-Management Workflows](https://arxiv.org/abs/2512.02230).
- [TraderBench](https://arxiv.org/abs/2603.00285): AI trading agents.
- ISDA, [Benchmarking Generative AI for CSA Clause Extraction and CDM Representation](https://www.isda.org/2025/05/15/benchmarking-generative-ai-for-csa-clause-extraction-and-cdm-representation/) (2025).
- Gardner et al., [Evaluating Models' Local Decision Boundaries via Contrast Sets](https://aclanthology.org/2020.findings-emnlp.117/) (2020): minimal changes that flip the gold answer, the idea behind the pairs.
- [FinMirror](https://huggingface.co/datasets/mingyang233/FinMirror): paired finance-calculation questions in which a variant should, or should not, change the answer.

---

© 2026 the author. All rights reserved. See [LICENSE](LICENSE).
