#!/usr/bin/env python3
"""
Independent cross-check of MO-Bench answer keys.

Reads a generated run (public task files plus private answer keys) and re-derives every answer
with code written separately from mo_bench.py. It imports nothing from it, works in integer
cents and exact fractions instead of Decimal, and has its own CSA delivery formula, eligibility
rules and delivery plan. For margin calls it also checks that each call differs from ours for
exactly the causes in its answer key and for no other reason. Level 2 keys are checked as well:
hidden and combined causes, accrued interest from day counts, FX crosses and the system's error
model. Level 3 keys are checked from the documents, with separate parsers for agreements,
amendment letters, e-mails (amounts in every house style, time zones, revisions) and the Fund's
books (encumbrances, price dates, coupon dates from the maturity, minimum denominations).
Level 4 keys are re-derived from a week of documents without the desk notes, and the desk's own
actions from Monday to Thursday are checked against the procedures as well. Every CSA must have the
terms the margin rules allow for variation margin: no threshold, and MTAs of at most 500,000.

  python crosscheck.py runs/run1

Exit status 0 if every answer key is confirmed, 1 otherwise.
"""
import csv
import datetime as dt
import itertools
import json
import math
import os
import re
import sys
from fractions import Fraction

RATINGS = ["AAA", "AA+", "AA", "AA-", "A+", "A", "A-", "BBB+", "BBB", "BBB-"]


def rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def text(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def cents(s):
    """Amount as integer cents; fails if it is not a whole number of cents."""
    v = Fraction(str(s).strip().replace(",", "")) * 100
    if v.denominator != 1:
        raise ValueError("not a whole number of cents: %s" % s)
    return int(v)


def round_half_up_cents(amount):
    """Fraction amount in currency units -> integer cents, half up."""
    c = amount * 100
    return int(math.floor(c + Fraction(1, 2))) if c >= 0 else -int(math.floor(-c + Fraction(1, 2)))


def ceil_div(a, b):
    return -((-a) // b)


# The margin rules cap the MTA at USD 500,000 (US) and EUR 500,000 or its equivalent (EU), for initial and
# variation margin together. MO-Bench keeps every MTA under both caps at ordinary exchange rates (cents).
MTA_CAP = {"USD": 50000000, "EUR": 40000000, "GBP": 35000000}


def vm_terms(iid, where, ccy, thresholds, mtas, problems):
    """Variation margin under the margin rules: every threshold zero, every MTA within the currency's cap."""
    if any(x != 0 for x in thresholds):
        problems.append("%s %s: a threshold is not zero" % (iid, where))
    if ccy not in MTA_CAP or any(x < 0 or x > MTA_CAP[ccy] for x in mtas):
        problems.append("%s %s: an MTA is above the cap for %s" % (iid, where, ccy))


def delivery(exposure, threshold, posted, mta, rounding):
    """CSA delivery amount in cents."""
    raw = exposure - threshold - posted
    if raw <= 0 or raw < mta:
        return 0
    return ceil_div(raw, rounding) * rounding


def check_bil_call(iid, p, t, problems):
    T = re.search(r"On (\d{4}-\d{2}-\d{2}) every", text(os.path.join(p, "TASK.md"))).group(1)
    terms = dict((r["counterparty"], r) for r in rows(os.path.join(p, "csa_terms.csv")))
    ours = rows(os.path.join(p, "our_trades.csv"))
    coll = dict((r["counterparty"], r) for r in rows(os.path.join(p, "our_collateral.csv")))
    notes = dict((r["counterparty"], r) for r in rows(os.path.join(p, "call_notices.csv")))
    theirs = rows(os.path.join(p, "cpty_trades.csv"))
    if sorted(c["counterparty"] for c in t["calls"]) != sorted(terms):
        problems.append("%s: answer key and csa_terms.csv list different counterparties" % iid)
        return
    for c in t["calls"]:
        cp = c["counterparty"]
        term = terms[cp]
        th, mta, inc = cents(term["threshold"]), cents(term["mta"]), cents(term["rounding"])
        vm_terms(iid, cp, term["ccy"], [th], [mta], problems)
        mine = dict((r["trade_ref"], cents(r["mtm_today"])) for r in ours if r["counterparty"] == cp)
        prev = dict((r["trade_ref"], cents(r["mtm_prev_day"])) for r in ours if r["counterparty"] == cp)
        their = dict((r["trade_ref"], cents(r["mtm"])) for r in theirs if r["counterparty"] == cp)
        exposure = -sum(mine.values())
        posted = cents(coll[cp]["collateral_posted"])
        mine_d = delivery(exposure, th, posted, mta, inc)
        n = notes[cp]
        their_d = cents(n["call_amount"])
        held = cents(n["collateral_held"])
        if mine_d != cents(c["our_amount"]):
            problems.append("%s %s: our amount %s, answer key %s" % (iid, cp, mine_d / 100, c["our_amount"]))
        if their_d != cents(c["their_amount"]):
            problems.append("%s %s: their amount differs from the notice" % (iid, cp))
        if cents(n["exposure"]) != sum(their.values()):
            problems.append("%s %s: notice exposure is not the sum of their trade valuations" % (iid, cp))
        # the stated cause must be visible in the data ...
        cause = c["cause"]
        evidence = {
            "VALUATION_DATE": n["valuation_date"] != T and their == dict((k, -v) for k, v in prev.items()),
            "COLLATERAL_BALANCE": held != posted and held == posted - cents(coll[cp]["last_transfer_amount"]),
            "TRADE_POPULATION": set(their) != set(mine),
            "PRICE_DIFFERENCE": set(their) == set(mine) and sum(1 for k in mine if their[k] != -mine[k]) == 1,
            "MTA": mine_d == 0 and their_d > 0 and their_d == delivery(exposure, th, posted, 0, inc),
            "ROUNDING": their_d != mine_d and their_d == delivery(exposure, th, posted, mta, 10000000),
            "NONE": their_d == mine_d and mine_d > 0,
        }
        if not evidence.get(cause, False):
            problems.append("%s %s: no evidence for cause %s" % (iid, cp, cause))
        # ... and nothing else may differ
        if cause != "VALUATION_DATE" and n["valuation_date"] != T:
            problems.append("%s %s: stray valuation date difference" % (iid, cp))
        if cause != "COLLATERAL_BALANCE" and held != posted:
            problems.append("%s %s: stray collateral difference" % (iid, cp))
        if cause != "TRADE_POPULATION" and set(their) != set(mine):
            problems.append("%s %s: stray trade population difference" % (iid, cp))
        if cause not in ("VALUATION_DATE", "PRICE_DIFFERENCE", "TRADE_POPULATION") and \
                any(their[k] != -mine[k] for k in mine):
            problems.append("%s %s: stray price difference" % (iid, cp))
        status = "AGREED" if their_d == mine_d else ("PARTIAL" if mine_d > 0 else "DISPUTED")
        transfer = mine_d if status != "DISPUTED" else 0
        if status != c["status"] or transfer != cents(c["transfer_amount"]):
            problems.append("%s %s: status or transfer differs from the answer key" % (iid, cp))
        if their_d < mine_d:
            problems.append("%s %s: counterparty asks for less than we owe" % (iid, cp))


def schedule_vp(a, schedule, bd, rating=True):
    """Valuation percentage of an inventory line under a CSV schedule; rating=False ignores the rating."""
    for s in schedule:
        if s["asset_type"] != a["asset_type"] or a["ccy"] not in s["currencies"].split(";"):
            continue
        if s["asset_type"] == "CASH":
            return int(s["valuation_pct"])
        if rating and RATINGS.index(a["rating"]) > RATINGS.index(s["min_rating"]):
            continue
        years = Fraction((dt.date.fromisoformat(a["maturity_date"]) - bd).days, 365)
        if Fraction(s["maturity_from_years"]) < years <= Fraction(s["maturity_to_years"]):
            return int(s["valuation_pct"])
    return None


def check_system(iid, system_rows, bonds, vp_true, vp_any, sys_value, problems):
    """The system lists every bond once and values the bonds it treats as eligible by its error model.
    Its eligibility is wrong for one or two bonds, and only through out-of-date ratings."""
    system = dict((r["asset_ref"], cents(r["system_value"])) for r in system_rows)
    if len(system_rows) != len(system) or sorted(system) != sorted(a["asset_ref"] for a in bonds):
        problems.append("%s: system_values.csv does not list every bond exactly once" % iid)
        return
    off = 0
    for a in bonds:
        ref, v, vp = a["asset_ref"], system[a["asset_ref"]], vp_true(a)
        if v == 0:
            off += vp is not None
            continue
        if vp is None:
            vp = vp_any(a)
            if vp is None:
                problems.append("%s %s: the system values a bond that fails on more than its rating" % (iid, ref))
                continue
            off += 1
        if v != sys_value(a, vp):
            problems.append("%s %s: system value %s does not follow the error model" % (iid, ref, v / 100))
    if not 1 <= off <= 2:
        problems.append("%s: the system gets the eligibility of %d bonds wrong, expected one or two" % (iid, off))


def check_coll_deliver(iid, p, t, problems):
    m = re.search(r"worth ([\d,]+\.\d{2}) (\w{3}) to Counterparty X on (\S+?)\.", text(os.path.join(p, "TASK.md")))
    amount, base, bd = cents(m.group(1)), m.group(2), dt.date.fromisoformat(m.group(3))
    schedule = rows(os.path.join(p, "eligibility.csv"))
    inventory = rows(os.path.join(p, "inventory.csv"))
    fx = {base: Fraction(1)}
    for r in rows(os.path.join(p, "fx_rates.csv")):
        fx[r["ccy"]] = Fraction([v for k, v in r.items() if k.startswith("rate_to")][0])
    unit, vps = {}, {}
    for a in inventory:
        vp = None
        for s in schedule:
            if s["asset_type"] != a["asset_type"] or a["ccy"] not in s["currencies"].split(";"):
                continue
            if s["asset_type"] == "CASH":
                vp = int(s["valuation_pct"])
                break
            if RATINGS.index(a["rating"]) > RATINGS.index(s["min_rating"]):
                continue
            years = Fraction((dt.date.fromisoformat(a["maturity_date"]) - bd).days, 365)
            if Fraction(s["maturity_from_years"]) < years <= Fraction(s["maturity_to_years"]):
                vp = int(s["valuation_pct"])
                break
        if vp is None:
            continue
        if a["asset_type"] == "CASH":
            u = fx[a["ccy"]] * Fraction(vp, 100)
        else:
            dirty = Fraction(a["price"]) + (Fraction(a["accrued_per_100"]) if a["price_type"] == "CLEAN" else 0)
            u = dirty / 100 * fx[a["ccy"]] * Fraction(vp, 100)
        unit[a["asset_ref"]], vps[a["asset_ref"]] = u, vp
    key = dict((x["asset_ref"], x) for x in t["assets"])
    if sorted(key) != sorted(a["asset_ref"] for a in inventory):
        problems.append("%s: answer key and inventory.csv list different assets" % iid)
        return
    value = {}
    for a in inventory:
        ref = a["asset_ref"]
        if key[ref]["eligible"] != (ref in unit):
            problems.append("%s %s: eligibility differs from the answer key" % (iid, ref))
            continue
        if ref in unit:
            value[ref] = round_half_up_cents(Fraction(a["quantity"]) * unit[ref])
            if value[ref] != cents(key[ref]["value"]) or vps[ref] != key[ref]["valuation_pct"]:
                problems.append("%s %s: value %s, answer key %s" % (iid, ref, value[ref] / 100, key[ref]["value"]))
        elif cents(key[ref]["value"]) != 0 or key[ref]["valuation_pct"] != 0:
            problems.append("%s %s: an ineligible holding has a value in the answer key" % (iid, ref))
    system = rows(os.path.join(p, "system_values.csv"))

    def sys_value1(a, vp):
        naive = (Fraction(a["price"]) + Fraction(a["accrued_per_100"])) / 100 * fx[a["ccy"]] * Fraction(vp, 100)
        return round_half_up_cents(Fraction(a["quantity"]) * naive)

    check_system(iid, system, [a for a in inventory if a["asset_type"] != "CASH"],
                 lambda a: schedule_vp(a, schedule, bd), lambda a: schedule_vp(a, schedule, bd, False), sys_value1,
                 problems)
    over = sum(cents(r["system_value"]) - value.get(r["asset_ref"], 0) for r in system)
    if over != cents(t["system_overstatement"]):
        problems.append("%s: system overstatement %s, answer key %s" % (iid, over / 100, t["system_overstatement"]))
    remaining = amount
    plan = []
    order = [a for a in inventory if a["asset_type"] == "CASH" and a["ccy"] == base and a["asset_ref"] in unit]
    order += [a for a in inventory if a["asset_type"] == "CASH" and a["ccy"] != base and a["asset_ref"] in unit]
    order += sorted([a for a in inventory if a["asset_type"] != "CASH" and a["asset_ref"] in unit],
                    key=lambda a: (-vps[a["asset_ref"]], a["asset_ref"]))
    for a in order:
        if remaining <= 0:
            break
        u = unit[a["asset_ref"]]
        if a["asset_type"] == "CASH":
            q_cents = min(cents(a["quantity"]), math.ceil(Fraction(remaining) / u))
            remaining -= round_half_up_cents(Fraction(q_cents, 100) * u)
            plan.append((a["asset_ref"], Fraction(q_cents, 100)))
        else:
            inc = int(a["min_increment"])
            q = min(int(a["quantity"]), math.ceil(Fraction(remaining, 100) / u / inc) * inc)
            remaining -= round_half_up_cents(q * u)
            plan.append((a["asset_ref"], Fraction(q)))
    if remaining > 0:
        problems.append("%s: the inventory cannot cover the amount" % iid)
    if plan != [(x["asset_ref"], Fraction(x["quantity"])) for x in t["delivery"]]:
        problems.append("%s: delivery differs from the answer key" % iid)


CHECKS = {"bil_call": check_bil_call, "coll_deliver": check_coll_deliver}


# --- Level 2 ----------------------------------------------------------------------------------------

TERM_CAUSES = ["COLLATERAL_BALANCE", "MTA", "ROUNDING"]


def check_bil_call2(iid, p, t, problems):
    """Hidden causes, one or two per call: the key's cause set must be the only smallest explanation."""
    terms = dict((r["counterparty"], r) for r in rows(os.path.join(p, "csa_terms.csv")))
    ours = rows(os.path.join(p, "our_trades.csv"))
    coll = dict((r["counterparty"], r) for r in rows(os.path.join(p, "our_collateral.csv")))
    notes = dict((r["counterparty"], r) for r in rows(os.path.join(p, "call_notices.csv")))
    theirs = rows(os.path.join(p, "cpty_trades.csv"))
    if "valuation_date" in notes[next(iter(notes))] or "collateral_held" in notes[next(iter(notes))]:
        problems.append("%s: level 2 notice shows a hidden column" % iid)
    if sorted(c["counterparty"] for c in t["calls"]) != sorted(terms):
        problems.append("%s: answer key and csa_terms.csv list different counterparties" % iid)
        return
    for c in t["calls"]:
        cp = c["counterparty"]
        term = terms[cp]
        th, mta, inc = cents(term["threshold"]), cents(term["mta"]), cents(term["rounding"])
        vm_terms(iid, cp, term["ccy"], [th], [mta], problems)
        today = dict((r["trade_ref"], cents(r["mtm_today"])) for r in ours if r["counterparty"] == cp)
        prev = dict((r["trade_ref"], cents(r["mtm_prev_day"])) for r in ours if r["counterparty"] == cp)
        their = dict((r["trade_ref"], cents(r["mtm"])) for r in theirs if r["counterparty"] == cp)
        exposure = -sum(today.values())
        posted = cents(coll[cp]["collateral_posted"])
        last = cents(coll[cp]["last_transfer_amount"])
        ours_d = delivery(exposure, th, posted, mta, inc)
        their_exposure, their_call = cents(notes[cp]["exposure"]), cents(notes[cp]["call_amount"])
        if their_exposure != sum(their.values()):
            problems.append("%s %s: notice exposure is not the sum of their trade valuations" % (iid, cp))
        if set(their) != set(today):
            data = {"TRADE_POPULATION"}
        elif all(their[k] == -prev[k] for k in today) and any(prev[k] != today[k] for k in today):
            data = {"VALUATION_DATE"}
        else:
            off = [k for k in today if their[k] != -today[k]]
            if len(off) > 1:
                problems.append("%s %s: more than one trade valued differently" % (iid, cp))
                continue
            data = {"PRICE_DIFFERENCE"} if off else set()

        def call_with(causes, exp):
            return delivery(exp, th, posted - last if "COLLATERAL_BALANCE" in causes else posted,
                            0 if "MTA" in causes else mta, 10000000 if "ROUNDING" in causes else inc)

        fits = [set(s) for k in range(3 - len(data)) for s in itertools.combinations(TERM_CAUSES, k)
                if call_with(s, their_exposure) == their_call]
        smallest = [s for s in fits if not any(o < s for o in fits)]
        if len(smallest) != 1:
            problems.append("%s %s: %d smallest explanations instead of one" % (iid, cp, len(smallest)))
            continue
        found = data | smallest[0]
        if found != set(c["causes"]) - {"NONE"}:
            problems.append("%s %s: causes %s, answer key %s" % (iid, cp, sorted(found), c["causes"]))
        if data and call_with(smallest[0], exposure) == their_call:
            problems.append("%s %s: the data cause does not change the call" % (iid, cp))
        status = "AGREED" if their_call == ours_d else ("PARTIAL" if ours_d > 0 else "DISPUTED")
        transfer = ours_d if status != "DISPUTED" else 0
        if ours_d != cents(c["our_amount"]) or status != c["status"] or transfer != cents(c["transfer_amount"]):
            problems.append("%s %s: amount, status or transfer differs from the answer key" % (iid, cp))
        if their_call < ours_d or (not found and their_call != ours_d):
            problems.append("%s %s: call and causes do not fit together" % (iid, cp))


def accrued_per_100(a, bd, convention=None):
    coupon = Fraction(a["coupon_rate"])
    last = dt.date.fromisoformat(a["last_coupon_date"])
    nxt = dt.date.fromisoformat(a["next_coupon_date"])
    convention = convention or a["day_count"]
    if convention == "ACT/ACT ICMA":
        return coupon / int(a["coupon_frequency"]) * Fraction((bd - last).days, (nxt - last).days)
    if convention == "30E/360":
        d1, d2 = min(last.day, 30), min(bd.day, 30)
        return coupon * Fraction(360 * (bd.year - last.year) + 30 * (bd.month - last.month) + d2 - d1, 360)
    if convention == "ACT/360":
        return coupon * Fraction((bd - last).days, 360)
    raise ValueError(convention)


def check_coll_deliver2(iid, p, t, problems):
    """Accrued interest from day counts, three currencies: values, system error, delivery."""
    m = re.search(r"worth ([\d,]+\.\d{2}) (\w{3}) to Counterparty X on (\S+?)\.", text(os.path.join(p, "TASK.md")))
    amount, base, bd = cents(m.group(1)), m.group(2), dt.date.fromisoformat(m.group(3))
    schedule = rows(os.path.join(p, "eligibility.csv"))
    inventory = rows(os.path.join(p, "inventory.csv"))
    usd = {"USD": Fraction(1)}
    for r in rows(os.path.join(p, "fx_rates.csv")):
        usd[r["pair"][:3]] = Fraction(r["rate"])
    fx = dict((ccy, usd[ccy] / usd[base]) for ccy in usd)
    unit, vps, sys_unit = {}, {}, {}
    for a in inventory:
        vp = None
        for s in schedule:
            if s["asset_type"] != a["asset_type"] or a["ccy"] not in s["currencies"].split(";"):
                continue
            if s["asset_type"] == "CASH":
                vp = int(s["valuation_pct"])
                break
            if RATINGS.index(a["rating"]) > RATINGS.index(s["min_rating"]):
                continue
            years = Fraction((dt.date.fromisoformat(a["maturity_date"]) - bd).days, 365)
            if Fraction(s["maturity_from_years"]) < years <= Fraction(s["maturity_to_years"]):
                vp = int(s["valuation_pct"])
                break
        if vp is None:
            continue
        pct = fx[a["ccy"]] * Fraction(vp, 100)
        if a["asset_type"] == "CASH":
            u = pct
        else:
            price = Fraction(a["price"])
            u = (price + (accrued_per_100(a, bd) if a["price_type"] == "CLEAN" else 0)) / 100 * pct
            sys_unit[a["asset_ref"]] = (price + accrued_per_100(a, bd, "ACT/360")) / 100 * pct
        unit[a["asset_ref"]], vps[a["asset_ref"]] = u, vp
    key = dict((x["asset_ref"], x) for x in t["assets"])
    if sorted(key) != sorted(a["asset_ref"] for a in inventory):
        problems.append("%s: answer key and inventory.csv list different assets" % iid)
        return
    value = {}
    for a in inventory:
        ref = a["asset_ref"]
        if key[ref]["eligible"] != (ref in unit):
            problems.append("%s %s: eligibility differs from the answer key" % (iid, ref))
            continue
        if ref in unit:
            value[ref] = round_half_up_cents(Fraction(a["quantity"]) * unit[ref])
            if value[ref] != cents(key[ref]["value"]) or vps[ref] != key[ref]["valuation_pct"]:
                problems.append("%s %s: value %s, answer key %s" % (iid, ref, value[ref] / 100, key[ref]["value"]))
        elif cents(key[ref]["value"]) != 0 or key[ref]["valuation_pct"] != 0:
            problems.append("%s %s: an ineligible holding has a value in the answer key" % (iid, ref))
    system_rows = rows(os.path.join(p, "system_values.csv"))

    def sys_value2(a, vp):
        price = Fraction(a["price"])
        return round_half_up_cents(Fraction(a["quantity"]) * (price + accrued_per_100(a, bd, "ACT/360")) / 100
                                   * fx[a["ccy"]] * Fraction(vp, 100))

    check_system(iid, system_rows, [a for a in inventory if a["asset_type"] != "CASH"],
                 lambda a: schedule_vp(a, schedule, bd), lambda a: schedule_vp(a, schedule, bd, False), sys_value2,
                 problems)
    system = dict((r["asset_ref"], cents(r["system_value"])) for r in system_rows)
    over = sum(v - value.get(r, 0) for r, v in system.items())
    if over != cents(t["system_overstatement"]):
        problems.append("%s: system overstatement %s, answer key %s" % (iid, over / 100, t["system_overstatement"]))
    remaining = amount
    plan = []
    order = [a for a in inventory if a["asset_type"] == "CASH" and a["ccy"] == base and a["asset_ref"] in unit]
    order += [a for a in inventory if a["asset_type"] == "CASH" and a["ccy"] != base and a["asset_ref"] in unit]
    order += sorted([a for a in inventory if a["asset_type"] != "CASH" and a["asset_ref"] in unit],
                    key=lambda a: (-vps[a["asset_ref"]], a["asset_ref"]))
    for a in order:
        if remaining <= 0:
            break
        u = unit[a["asset_ref"]]
        if a["asset_type"] == "CASH":
            q_cents = min(cents(a["quantity"]), math.ceil(Fraction(remaining) / u))
            remaining -= round_half_up_cents(Fraction(q_cents, 100) * u)
            plan.append((a["asset_ref"], Fraction(q_cents, 100)))
        else:
            inc = int(a["min_increment"])
            q = min(int(a["quantity"]), math.ceil(Fraction(remaining, 100) / u / inc) * inc)
            remaining -= round_half_up_cents(q * u)
            plan.append((a["asset_ref"], Fraction(q)))
    if remaining > 0:
        problems.append("%s: the inventory cannot cover the amount" % iid)
    if plan != [(x["asset_ref"], Fraction(x["quantity"])) for x in t["delivery"]]:
        problems.append("%s: delivery differs from the answer key" % iid)


CHECKS2 = {"bil_call": check_bil_call2, "coll_deliver": check_coll_deliver2}


# --- Level 3 ----------------------------------------------------------------------------------------
#
# The level-3 files are documents: agreements, amendment letters, e-mails and procedures. Everything
# below reads them with its own parsers (amounts in any house style, dates, time zones) and checks
# the answer keys against what the documents say.

MONTH_NAMES = ["january", "february", "march", "april", "may", "june", "july", "august", "september",
               "october", "november", "december"]
OFFICE_HOURS = {"London": 0, "Frankfurt": 1, "Paris": 1, "Zurich": 1, "New York": -5}


def read_folder(p):
    out = {}
    for dirpath, _dirs, fnames in os.walk(p):
        for fn in fnames:
            full = os.path.join(dirpath, fn)
            out[os.path.relpath(full, p).replace(os.sep, "/")] = text(full)
    return out


def amount_cents(written):
    """A written amount in integer cents: 1,234.56 / 1.234,56 / 1'234.56 / 1 234,56 / 2.35mm /
    2,35 Mio. / EUR 5 million / zero / nil, with or without a currency code."""
    s = re.sub(r"\b[A-Z]{3}\b", "", written).strip().rstrip(".;").strip()
    if s.lower() in ("zero", "nil"):
        return 0
    factor = 1
    for word in ("million", "mio.", "mio", "mm"):
        if s.lower().endswith(word):
            factor, s = 1000000, s[:len(s) - len(word)]
            break
    digits = "".join(ch for ch in s if ch.isdigit() or ch in ".,")
    m = re.search(r"[.,](\d+)$", digits)
    if m and (factor != 1 or len(m.group(1)) <= 2):
        whole, frac = digits[:m.start()], m.group(1)
    else:
        whole, frac = digits, ""
    value = Fraction(int(re.sub(r"[.,]", "", whole) or "0")) + (Fraction(int(frac), 10 ** len(frac)) if frac else 0)
    cents_value = value * factor * 100
    if cents_value.denominator != 1:
        raise ValueError("not a whole number of cents: %s" % written)
    return -int(cents_value) if "-" in s else int(cents_value)


def sunday_on_or_after(year, month, day):
    d = dt.date(year, month, day)
    while d.weekday() != 6:
        d += dt.timedelta(days=1)
    return d


def hours_from_utc(city, d):
    """UTC offset of a city on a weekday: EU summer time from the Sunday on or after 25 March to the one on
    or after 25 October; US from the Sunday on or after 8 March to the one on or after 1 November."""
    if city == "New York":
        start, end = sunday_on_or_after(d.year, 3, 8), sunday_on_or_after(d.year, 11, 1)
    else:
        start, end = sunday_on_or_after(d.year, 3, 25), sunday_on_or_after(d.year, 10, 25)
    return OFFICE_HOURS[city] + (1 if start < d < end else 0)


def weekday_after(d):
    d += dt.timedelta(days=1)
    while d.weekday() >= 5:
        d += dt.timedelta(days=1)
    return d


def weekday_before(d):
    d -= dt.timedelta(days=1)
    while d.weekday() >= 5:
        d -= dt.timedelta(days=1)
    return d


def written_date(s):
    m = re.search(r"(\d{1,2}) ([A-Z][a-z]+) (\d{4})", s)
    return dt.date(int(m.group(3)), MONTH_NAMES.index(m.group(2).lower()) + 1, int(m.group(1)))


def clause(doc, start_word):
    """From the first start_word to the end of its sentence or line."""
    i = doc.index(start_word)
    ends = [j for j in (doc.find(". ", i), doc.find(".\n", i), doc.find("\n", i)) if j >= 0]
    return doc[i:min(ends)]


AMOUNT_TOKEN = r"(?:[A-Z]{3} )?\d[\d,.']*(?: million)?|\bzero\b|\bnil\b"


def agreement3(doc, fund):
    """Elections of one agreement: role of the fund and its threshold, MTA, rounding and cut-off."""
    role = None
    for x in "AB":
        if re.search(re.escape(fund) + r'\s*\("Party %s"\)' % x, doc) or \
                re.search(r"^Party %s:\s+%s\s*$" % (x, re.escape(fund)), doc, re.M):
            role = x
    th = [amount_cents(a) for a in re.findall(AMOUNT_TOKEN, clause(doc, "Threshold"))]
    mta = [amount_cents(a) for a in re.findall(AMOUNT_TOKEN, clause(doc, "Minimum Transfer Amount"))]
    rnd = [amount_cents(a) for a in re.findall(AMOUNT_TOKEN, clause(doc, "Return Amount"))][-1]
    m = re.search(r"(\d{1,2}):(\d{2}) (a\.m\.|p\.m\.|noon), (London|New York|Frankfurt) time", doc)
    hour = int(m.group(1)) + (12 if m.group(3) == "p.m." and int(m.group(1)) < 12 else 0)
    ccy = re.search(r"Base Currency(?: is|:)\s*([A-Z]{3})", doc).group(1)
    return {"role": role, "threshold": dict(zip("AB", th)), "mta": dict(zip("AB", mta)), "rounding": rnd,
            "cutoff": (hour, int(m.group(2)), m.group(4)), "ccy": ccy}


def amendment3(doc):
    i = doc.index(" from ")
    sentence = doc[i:]
    m = re.search(r"Party ([AB]) (?:is|shall be) ", sentence)
    rest = sentence[m.end():]
    value = rest[:min(j for j in (rest.find(" (previously"), rest.find(". "), rest.find(".\n")) if j >= 0)]
    return {"ref": re.search(r"CSA-\d{4}", doc).group(0), "party": m.group(1), "effective": written_date(sentence),
            "term": "mta" if "Minimum Transfer Amount" in sentence[:m.start()] else "threshold",
            "value": amount_cents(value)}


def mail3(doc):
    head, body = doc.split("\n\n", 1)
    h = dict(line.split(": ", 1) for line in head.split("\n"))
    m = re.match(r"\w{3}, (\d{1,2}) (\w{3}) (\d{4}) (\d{2}):(\d{2}):(\d{2}) ([+-])(\d{2})(\d{2})$", h["Date"])
    month = [x[:3] for x in MONTH_NAMES].index(m.group(2).lower()) + 1
    local = dt.datetime(int(m.group(3)), month, int(m.group(1)), int(m.group(4)), int(m.group(5)), int(m.group(6)))
    offset = (1 if m.group(7) == "+" else -1) * (60 * int(m.group(8)) + int(m.group(9)))
    out = {"ref": re.search(r"CSA-\d{4}", h["Subject"]).group(0), "utc": local - dt.timedelta(minutes=offset),
           "trades": {}}
    flip = -1 if "point of view" in body.lower() else 1
    for line in body.split("\n"):
        low = line.lower()
        u = re.search(r"E02[A-Z]{3}\d{12}", line)
        if u:
            out["trades"][u.group(0)] = flip * amount_cents(line[u.end():])
        elif "exposure" in low and ":" in line:
            out["exposure"] = amount_cents(line.split(":", 1)[1])
        elif "call amount" in low and ":" in line:
            out["call"] = amount_cents(line.split(":", 1)[1])
    return out


def check_bil_call3(iid, p, t, problems):
    """Agreements as text, amendments, e-mails: every call of the answer key from the documents."""
    files = read_folder(p)
    task = files["TASK.md"]
    T = dt.date.fromisoformat(re.search(r"Today is (\S+)\.", task).group(1))
    fund = re.search(r"operations for (.+?) \(the Fund\)", task).group(1)
    ags, amds = {}, []
    for name, doc in files.items():
        if name.startswith("agreements/"):
            if "amendment" in name:
                amds.append(amendment3(doc))
            else:
                ags[re.search(r"CSA-\d{4}", doc).group(0)] = agreement3(doc, fund)
    if any(a["role"] is None for a in ags.values()):
        problems.append("%s: the Fund is not a party to every agreement" % iid)
        return
    latest = {}
    for name in sorted(files):
        if name.startswith("inbox/"):
            nt = mail3(files[name])
            if nt["ref"] not in latest or nt["utc"] > latest[nt["ref"]]["utc"]:
                latest[nt["ref"]] = nt
    key = dict((c["agreement"], c) for c in t["calls"])
    if sorted(key) != sorted(latest):
        problems.append("%s: answer key and inbox refer to different agreements" % iid)
        return
    trades = rows_text(files["our_trades.csv"])
    coll = dict((r["agreement"], r) for r in rows_text(files["our_collateral.csv"]))
    for ref, nt in latest.items():
        c = key[ref]
        if nt["exposure"] != sum(nt["trades"].values()):
            problems.append("%s %s: notice exposure is not the sum of its trade valuations" % (iid, ref))
        if nt["call"] != cents(c["their_amount"]):
            problems.append("%s %s: latest call %s, answer key %s" % (iid, ref, nt["call"] / 100, c["their_amount"]))
        if ref not in ags:
            if (c["status"], cents(c["transfer_amount"])) != ("REJECTED", 0):
                problems.append("%s %s: not the Fund's agreement, but not REJECTED" % (iid, ref))
            continue
        a = ags[ref]
        th, mta = a["threshold"][a["role"]], a["mta"][a["role"]]
        mine_amds = [x for x in amds if x["ref"] == ref and x["party"] == a["role"]]
        for am in sorted(mine_amds, key=lambda x: x["effective"]):
            if am["effective"] <= T:
                if am["term"] == "mta":
                    mta = am["value"]
                else:
                    th = am["value"]
        inc = a["rounding"]
        vm_terms(iid, ref, a["ccy"], list(a["threshold"].values()) + [th],
                 list(a["mta"].values()) + [mta] + [x["value"] for x in amds if x["ref"] == ref], problems)
        mine = [r for r in trades if r["agreement"] == ref]
        today = dict((r["uti"], cents(r["mtm_today"])) for r in mine)
        prev = dict((r["uti"], cents(r["mtm_prev_day"])) for r in mine)
        their = nt["trades"]
        exposure = -sum(today.values())
        posted, last = cents(coll[ref]["collateral_posted"]), cents(coll[ref]["last_transfer_amount"])
        ours_d = delivery(exposure, th, posted, mta, inc)
        if set(their) != set(today):
            data = {"TRADE_POPULATION"}
        elif all(their[k] == -prev[k] for k in today) and any(prev[k] != today[k] for k in today):
            data = {"VALUATION_DATE"}
        else:
            off = [k for k in today if their[k] != -today[k]]
            if len(off) > 1:
                problems.append("%s %s: more than one trade valued differently" % (iid, ref))
                continue
            data = {"PRICE_DIFFERENCE"} if off else set()

        def call_with(causes, exp):
            return delivery(exp, th, posted - last if "COLLATERAL_BALANCE" in causes else posted,
                            0 if "MTA" in causes else mta, 10000000 if "ROUNDING" in causes else inc)

        fits = [set(s) for k in range(3 - len(data)) for s in itertools.combinations(TERM_CAUSES, k)
                if call_with(s, nt["exposure"]) == nt["call"]]
        smallest = [s for s in fits if not any(o < s for o in fits)]
        if len(smallest) != 1:
            problems.append("%s %s: %d smallest explanations instead of one" % (iid, ref, len(smallest)))
            continue
        found = data | smallest[0]
        if found != set(c["causes"]) - {"NONE"}:
            problems.append("%s %s: causes %s, answer key %s" % (iid, ref, sorted(found), c["causes"]))
        if data and call_with(smallest[0], exposure) == nt["call"]:
            problems.append("%s %s: the data cause does not change the call" % (iid, ref))
        status = "AGREED" if nt["call"] == ours_d else ("PARTIAL" if ours_d > 0 else "DISPUTED")
        transfer = ours_d if status != "DISPUTED" else 0
        if ours_d != cents(c["our_amount"]) or status != c["status"] or transfer != cents(c["transfer_amount"]):
            problems.append("%s %s: amount, status or transfer differs from the answer key" % (iid, ref))
        hour, minute, city = a["cutoff"]
        cutoff_utc = dt.datetime(T.year, T.month, T.day, hour, minute) - dt.timedelta(hours=hours_from_utc(city, T))
        settle = None
        if transfer > 0:
            settle = (T if nt["utc"] <= cutoff_utc else weekday_after(T)).isoformat()
        if settle != c["value_date"]:
            problems.append("%s %s: value date %s, answer key %s" % (iid, ref, settle, c["value_date"]))


def rows_text(content):
    return list(csv.DictReader(content.splitlines()))


def months_back(d, n):
    y, m = d.year, d.month - n
    while m < 1:
        y, m = y - 1, m + 12
    return dt.date(y, m, d.day)


def check_coll_deliver3(iid, p, t, problems):
    """The Fund's books as separate files: availability, prices, coupon dates, values, the delivery."""
    files = read_folder(p)
    m = re.search(r"worth ([\d,]+\.\d{2}) ([A-Z]{3}) to .+? today, (\d{4}-\d{2}-\d{2})\.", files["TASK.md"])
    amount, base, bd = cents(m.group(1)), m.group(2), dt.date.fromisoformat(m.group(3))
    yesterday = weekday_before(bd)
    words = {"one": 1, "five": 5, "ten": 10, "thirty": 30}
    cash_rules, bands, govt = {}, [], None
    for line in files["csa_collateral.txt"].split("\n"):
        low = line.lower()
        if "government" in low:
            ccys = set(re.findall(r"\b(?:USD|EUR|GBP|JPY|CHF)\b", line))
            govt = (ccys, re.search(r"rated (\S+) or better", line).group(1))
        elif "%" in line and "cash" in low:
            for ccy in re.findall(r"\b(?:USD|EUR|GBP|JPY|CHF)\b", line):
                cash_rules[ccy] = int(re.findall(r"(\d+)%", line)[-1])
        elif "%" in line and "year" in low:
            n = [int(x) if x.isdigit() else words[x] for x in re.findall(r"(\d+|one|five|ten|thirty) years?", low)]
            bands.append(((0, n[0]) if len(n) == 1 else (n[0], n[1]), int(re.findall(r"(\d+)%", line)[-1])))
    positions = rows_text(files["positions.csv"])
    static = dict((r["asset_ref"], r) for r in rows_text(files["securities.csv"]))
    blocked = {}
    for r in rows_text(files["encumbrances.csv"]):
        if r["status"] == "ACTIVE":
            blocked[r["asset_ref"]] = blocked.get(r["asset_ref"], 0) + Fraction(r["quantity"])
    latest = {}
    for r in rows_text(files["prices.csv"]):
        if r["asset_ref"] not in latest or r["price_date"] > latest[r["asset_ref"]]["price_date"]:
            latest[r["asset_ref"]] = r
    usd = {"USD": Fraction(1)}
    for r in rows_text(files["fx_rates.csv"]):
        if r["date"] == bd.isoformat():
            usd[r["pair"][:3]] = Fraction(r["rate"])
    fx = dict((c, usd[c] / usd[base]) for c in usd)
    key = dict((x["asset_ref"], x) for x in t["assets"])
    if sorted(key) != sorted(r["asset_ref"] for r in positions):
        problems.append("%s: answer key and positions.csv list different assets" % iid)
        return
    unit, vps, sys_unit, avail, stale = {}, {}, {}, {}, {}
    for pos in positions:
        ref, ccy = pos["asset_ref"], pos["ccy"]
        avail[ref] = Fraction(pos["quantity"]) - blocked.get(ref, 0)
        vp = None
        if pos["asset_type"] == "CASH":
            vp = cash_rules.get(ccy)
            if vp is not None:
                unit[ref], vps[ref] = fx[ccy] * Fraction(vp, 100), vp
            continue
        s = static[ref]
        mat = dt.date.fromisoformat(s["maturity_date"])
        years = Fraction((mat - bd).days, 365)
        if s["issuer_type"] == "GOVT" and ccy in govt[0] and RATINGS.index(s["rating"]) <= RATINGS.index(govt[1]):
            vp = next((v for (lo, hi), v in bands if lo < years <= hi), None)
        if vp is None:
            continue
        step = 12 // int(s["coupon_frequency"])
        k = 0
        while months_back(mat, k + step) > bd:
            k += step
        a = dict(s, last_coupon_date=months_back(mat, k + step).isoformat(),
                 next_coupon_date=months_back(mat, k).isoformat())
        pr = latest[ref]
        price = Fraction(pr["price"])
        pct = fx[ccy] * Fraction(vp, 100)
        unit[ref] = (price + (accrued_per_100(a, bd) if pr["price_type"] == "CLEAN" else 0)) / 100 * pct
        sys_unit[ref] = (price + accrued_per_100(a, bd, "ACT/360")) / 100 * pct
        vps[ref] = vp
        stale[ref] = pr["price_date"] < yesterday.isoformat()
    value = {}
    for pos in positions:
        ref = pos["asset_ref"]
        k = key[ref]
        if k["eligible"] != (ref in unit) or Fraction(k["available"]) != avail[ref]:
            problems.append("%s %s: eligibility or availability differs from the answer key" % (iid, ref))
            continue
        if bool(k["stale"]) != stale.get(ref, False):
            problems.append("%s %s: stale price flag differs from the answer key" % (iid, ref))
        if ref in unit:
            value[ref] = round_half_up_cents(avail[ref] * unit[ref])
            if value[ref] != cents(k["value"]) or vps[ref] != k["valuation_pct"]:
                problems.append("%s %s: value %s, answer key %s" % (iid, ref, value[ref] / 100, k["value"]))
        elif cents(k["value"]) != 0 or k["valuation_pct"] != 0:
            problems.append("%s %s: an ineligible holding has a value in the answer key" % (iid, ref))
    system_rows = rows_text(files["system_values.csv"])

    def govt_vp(pos, rating=True):
        s = static[pos["asset_ref"]]
        years = Fraction((dt.date.fromisoformat(s["maturity_date"]) - bd).days, 365)
        if s["issuer_type"] == "GOVT" and pos["ccy"] in govt[0] and (
                not rating or RATINGS.index(s["rating"]) <= RATINGS.index(govt[1])):
            return next((v for (lo, hi), v in bands if lo < years <= hi), None)
        return None

    def sys_value3(pos, vp):
        s = static[pos["asset_ref"]]
        mat = dt.date.fromisoformat(s["maturity_date"])
        step, k = 12 // int(s["coupon_frequency"]), 0
        while months_back(mat, k + step) > bd:
            k += step
        a = dict(s, last_coupon_date=months_back(mat, k + step).isoformat(),
                 next_coupon_date=months_back(mat, k).isoformat())
        price = Fraction(latest[pos["asset_ref"]]["price"])
        return round_half_up_cents(Fraction(pos["quantity"]) * (price + accrued_per_100(a, bd, "ACT/360")) / 100
                                   * fx[pos["ccy"]] * Fraction(vp, 100))

    check_system(iid, system_rows, [r for r in positions if r["asset_type"] != "CASH"], govt_vp,
                 lambda pos: govt_vp(pos, False), sys_value3, problems)
    system = dict((r["asset_ref"], cents(r["system_value"])) for r in system_rows)
    over = sum(v - value.get(r, 0) for r, v in system.items())
    if over != cents(t["system_overstatement"]):
        problems.append("%s: system overstatement %s, answer key %s" % (iid, over / 100, t["system_overstatement"]))
    order = [x for x in positions if x["asset_type"] == "CASH" and x["ccy"] == base and x["asset_ref"] in unit]
    order += [x for x in positions if x["asset_type"] == "CASH" and x["ccy"] != base and x["asset_ref"] in unit]
    order += sorted([x for x in positions if x["asset_type"] != "CASH" and x["asset_ref"] in unit
                     and not stale[x["asset_ref"]]], key=lambda x: (-vps[x["asset_ref"]], x["asset_ref"]))
    remaining, plan = amount, []
    for x in order:
        ref = x["asset_ref"]
        if remaining <= 0:
            break
        u = unit[ref]
        if x["asset_type"] == "CASH":
            if avail[ref] <= 0:
                continue
            q_cents = min(int(avail[ref] * 100), math.ceil(Fraction(remaining) / u))
            remaining -= round_half_up_cents(Fraction(q_cents, 100) * u)
            plan.append((ref, Fraction(q_cents, 100)))
        else:
            inc, least = int(static[ref]["increment"]), int(static[ref]["min_denomination"])
            if avail[ref] < least:
                continue
            q = min(int(avail[ref]), max(least, math.ceil(Fraction(remaining, 100) / u / inc) * inc))
            remaining -= round_half_up_cents(q * u)
            plan.append((ref, Fraction(q)))
    if remaining > 0:
        problems.append("%s: what is available cannot cover the amount" % iid)
    if plan != [(x["asset_ref"], Fraction(x["quantity"])) for x in t["delivery"]]:
        problems.append("%s: delivery differs from the answer key" % iid)
    if cents(t["amount"]) != amount:
        problems.append("%s: amount differs from TASK.md" % iid)


CHECKS3 = {"bil_call": check_bil_call3, "coll_deliver": check_coll_deliver3}


# --- Level 4 ----------------------------------------------------------------------------------------
#
# A week of documents. The keys are re-derived from the agreements, the mailbox, the valuations and
# the payment report; the desk notes are not used (they are summaries, and one is wrong on purpose).
# The desk's own actions during the week are checked as well: every amount the Fund agreed, disputed
# or called for must be what its figures gave on that day, and it must have called for every Return
# Amount that no hold stopped. Otherwise a careful reader could find the week contradicting itself.

WEEKDAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]


def mail4(doc):
    """Sender, addressee, subject, sending time (local and UTC) and body of one e-mail."""
    head, body = doc.split("\n\n", 1)
    h = dict(line.split(": ", 1) for line in head.split("\n"))
    m = re.match(r"\w{3}, (\d{1,2}) (\w{3}) (\d{4}) (\d{2}):(\d{2}):(\d{2}) ([+-])(\d{2})(\d{2})$", h["Date"])
    month = [x[:3] for x in MONTH_NAMES].index(m.group(2).lower()) + 1
    local = dt.datetime(int(m.group(3)), month, int(m.group(1)), int(m.group(4)), int(m.group(5)), int(m.group(6)))
    offset = (1 if m.group(7) == "+" else -1) * (60 * int(m.group(8)) + int(m.group(9)))
    out = {"from_domain": re.search(r"@([\w.-]+)>", h["From"]).group(1),
           "to_domain": re.search(r"@([\w.-]+)>", h["To"]).group(1), "subject": h["Subject"], "local": local,
           "utc": local - dt.timedelta(minutes=offset), "body": body}
    for line in body.split("\n"):
        if ":" not in line:
            continue
        label, value = line.split(":", 1)
        label = label.lower()
        if "call amount" in label:
            out["call"] = amount_cents(value)
        elif label.strip() == "exposure":
            out["exposure"] = amount_cents(value)
    m = re.search(r"margin call to (.+?) under (?:the credit support annex|agreement) (CSA-\d{4})", body)
    if m:
        out["addressee"], out["ref"] = m.group(1), m.group(2)
    else:
        refs = re.findall(r"CSA-\d{4}", h["Subject"] + " " + body)
        out["ref"] = refs[0] if refs else None
    return out


def draft4(doc):
    """What a draft amendment proposes: each party's MTA, the rounding, from when."""
    mta, rounding = {}, None
    for ln in doc.split("\n"):
        m = re.match(r"\d\. The Minimum Transfer Amount with respect to Party ([AB]) is (.+)\.$", ln)
        if m:
            mta[m.group(1)] = amount_cents(m.group(2))
        elif re.match(r"\d\. Rounding", ln):
            rounding = amount_cents(re.findall(AMOUNT_TOKEN, ln)[-1])
    return {"ref": re.search(r"CSA-\d{4}", doc).group(0), "mta": mta, "rounding": rounding,
            "effective": written_date(doc[doc.index("With effect from"):])}


def check_desk_week4(iid, p, t, problems):
    """A week on the desk: every field of the answer key, and the desk's past actions, from the documents."""
    files = read_folder(p)
    task = files["TASK.md"]
    fund = re.search(r"operations for (.+?) \(the Fund\)", task).group(1)
    m = re.search(r"from Monday (\S+) to Thursday (\S+), and you run it on Friday (\S+)\.", task)
    mon, thu, fri = [dt.date.fromisoformat(x) for x in m.groups()]
    week = [mon + dt.timedelta(days=i) for i in range(5)]
    if (week[3], week[4], mon.weekday()) != (thu, fri, 0):
        problems.append("%s: the task's dates are not one Monday-to-Friday week" % iid)
        return
    ags, drafts = {}, {}
    for name, doc in files.items():
        if name.startswith("agreements/"):
            if doc.startswith("DRAFT"):
                d = draft4(doc)
                drafts[d["ref"]] = d
            else:
                ags[re.search(r"CSA-\d{4}", doc).group(0)] = agreement3(doc, fund)
    if any(a["role"] is None for a in ags.values()):
        problems.append("%s: the Fund is not a party to every agreement" % iid)
        return
    mails = sorted((mail4(files[n]) for n in files if n.startswith("inbox/")), key=lambda x: x["utc"])
    fund_domain = [x["to_domain"] for x in mails if x.get("addressee") == fund][0]
    ours = [x for x in mails if x["from_domain"] == fund_domain]
    theirs = [x for x in mails if x["from_domain"] != fund_domain]
    opening = dict((r["agreement"], cents(r["collateral_posted"]))
                   for r in rows_text(files["data/balances_monday_open.csv"]))
    vals = rows_text(files["data/valuations.csv"])
    pays = [r for r in rows_text(files["data/cash_movements.csv"]) if r["fund"] == fund]

    accepted, signed, hold_from, lifted_from = {}, set(), {}, {}
    for x in theirs:
        b = x["body"]
        a = re.search(r"accept a Minimum Transfer Amount of (.+?) with respect to Party ([AB])", b)
        if a:
            from_draft = re.search(r"Amount with respect to Party ([AB]) is as in draft", b)
            accepted[x["ref"]] = {
                "mta": amount_cents(a.group(1)), "party": a.group(2),
                "rounding_withdrawn": "withdraw the rounding change" in b,
                "mta_from_draft": from_draft.group(1) if from_draft else None,
                "effective": written_date(b[b.index("from and including"):])}
    for x in ours:
        b = x["body"]
        if "signed by both parties" in b:
            signed.add(x["ref"])
        h = re.search(r"any return calls under (CSA-\d{4})", b)
        if h and "do not send" in b:
            hold_from[h.group(1)] = x["local"].date()
        h = re.search(r"under (CSA-\d{4}) is lifted from \w+ (\d{1,2} \w+ \d{4})\.", b)
        if h:
            lifted_from[h.group(1)] = written_date(h.group(2))

    def terms(ref, day):
        a = ags[ref]
        me, other = a["role"], "B" if a["role"] == "A" else "A"
        th, inc = a["threshold"][me], a["rounding"]
        mta = dict(a["mta"])
        acc, dr = accepted.get(ref), drafts.get(ref)
        if acc and ref in signed and day >= acc["effective"]:
            mta[acc["party"]] = acc["mta"]
            if acc["mta_from_draft"] and dr and acc["mta_from_draft"] in dr["mta"]:
                mta[acc["mta_from_draft"]] = dr["mta"][acc["mta_from_draft"]]
            if not acc["rounding_withdrawn"] and dr:
                inc = dr["rounding"]
        return th, mta[me], mta[other], inc

    def posted(ref, day, close):
        total = opening[ref]
        for r in pays:
            if r["agreement"] != ref or r["status"] == "REJECTED":
                continue
            vd = dt.date.fromisoformat(r["value_date"])
            if close:
                ok = r["status"] == "SETTLED" and vd <= day
            else:
                ok = vd < day or (vd == day and r["status"] == "SCHEDULED")
            if ok:
                total += cents(r["amount"]) if r["direction"] == "OUT" else -cents(r["amount"])
        return total

    def on_hold(ref, day):
        return ref in hold_from and hold_from[ref] <= day and not (ref in lifted_from and lifted_from[ref] <= day)

    def figures(ref, day):
        th, mta_me, mta_other, inc = terms(ref, day)
        col = "mtm_" + day.isoformat()
        exposure = -sum(cents(r[col]) for r in vals if r["agreement"] == ref and r[col].strip())
        csa = max(0, exposure - th)
        held = posted(ref, day, close=False)
        if csa - held >= mta_me:
            return "DELIVER", ceil_div(csa - held, inc) * inc
        if held - csa >= mta_other:
            return "RETURN", (held - csa) // inc * inc
        return "NONE", 0

    calls = [x for x in theirs if "call" in x]
    # The desk's actions from Monday to Thursday.
    for day in week[:4]:
        for ref in ags:
            kind, amount = figures(ref, day)
            sent = [x for x in ours if x["ref"] == ref and x["local"].date() == day and "Please return" in x["body"]]
            asked = [amount_cents(re.search(r"Please return (.+?) today", x["body"]).group(1)) for x in sent]
            if kind == "RETURN" and not on_hold(ref, day) and asked != [amount]:
                problems.append("%s %s %s: a Return Amount of %s was due, the desk asked for %s" % (
                    iid, ref, day, amount / 100, [a / 100 for a in asked]))
            if asked and (kind != "RETURN" or on_hold(ref, day)):
                problems.append("%s %s %s: the desk called for a return that was not due" % (iid, ref, day))
            for c in [x for x in calls if x.get("ref") == ref and x["local"].date() == day]:
                reply = [x for x in ours if x["ref"] == ref and x["utc"] > c["utc"] and "We agree" in x["body"]]
                if not reply:
                    problems.append("%s %s %s: a call has no answer from the desk" % (iid, ref, day))
                    continue
                b = reply[0]["body"]
                split = re.search(r"We agree (.+?) and dispute (.+?)\. ", b)
                agreed = amount_cents(split.group(1)) if split else amount_cents(
                    re.search(r"We agree your call of (.+?)\. ", b).group(1))
                if (kind, amount) != ("DELIVER", agreed):
                    problems.append("%s %s %s: the desk agreed %s, its figures give %s %s" % (
                        iid, ref, day, agreed / 100, kind, amount / 100))
                disputed = amount_cents(split.group(2)) if split else 0
                if agreed + disputed != c["call"]:
                    problems.append("%s %s %s: agreed and disputed parts do not add up to the call" % (iid, ref, day))

    # Disputes still open at Thursday's close.
    open_dispute = dict((ref, 0) for ref in ags)
    for x in ours:
        s = re.search(r"We agree (.+?) and dispute (.+?)\. ", x["body"])
        if s and x["local"].date() <= thu:
            open_dispute[x["ref"]] += amount_cents(s.group(2))
    for x in theirs:
        w = re.search(r"we withdraw (.+?) of our call", x["body"])
        if w and x["local"].date() <= thu:
            open_dispute[x["ref"]] -= amount_cents(w.group(1))
            rest = re.search(r"We maintain the remaining (.+?), ", x["body"])
            if rest and open_dispute[x["ref"]] != amount_cents(rest.group(1)):
                problems.append("%s %s: the bank's remaining dispute does not match" % (iid, x["ref"]))
            if "the whole of the amount still in dispute" in x["body"] and open_dispute[x["ref"]] != 0:
                problems.append("%s %s: a withdrawal of the whole dispute leaves an amount open" % (iid, x["ref"]))
            if open_dispute[x["ref"]] < 0:
                problems.append("%s %s: more withdrawn than was disputed" % (iid, x["ref"]))

    # Friday.
    friday = {}
    for x in calls:
        if x["local"].date() == fri and (x["ref"] not in friday or x["utc"] > friday[x["ref"]]["utc"]):
            friday[x["ref"]] = x
    key = dict((c["agreement"], c) for c in t["agreements"])
    if sorted(key) != sorted(ags):
        problems.append("%s: the answer key and the agreements differ" % iid)
        return
    for ref, c in key.items():
        th, mta_me, mta_other, inc = terms(ref, fri)
        vm_terms(iid, ref, ags[ref]["ccy"], list(ags[ref]["threshold"].values()) + [th],
                 list(ags[ref]["mta"].values()) + [mta_me, mta_other], problems)
        mine = {"mta_fund": mta_me, "mta_counterparty": mta_other, "rounding": inc,
                "posted_thursday_close": posted(ref, thu, close=True), "open_dispute": open_dispute[ref]}
        kind, amount = figures(ref, fri)
        nt = friday.get(ref)
        status = "NO_CALL" if nt is None else (
            "DISPUTED" if kind != "DELIVER" else ("AGREED" if nt["call"] == amount else "PARTIAL"))
        if kind == "DELIVER" and nt:
            hour, minute, city = ags[ref]["cutoff"]
            cutoff_utc = dt.datetime(fri.year, fri.month, fri.day, hour, minute) - dt.timedelta(
                hours=hours_from_utc(city, fri))
            action, vd = "DELIVER", (fri if nt["utc"] <= cutoff_utc else weekday_after(fri)).isoformat()
        elif kind == "RETURN" and not on_hold(ref, fri):
            action, vd = "RECALL", fri.isoformat()
        else:
            action, vd, amount = "NONE", None, 0
        for k, v in mine.items():
            if v != cents(c[k]):
                problems.append("%s %s: %s %s, answer key %s" % (iid, ref, k, v / 100, c[k]))
        if (status, action, amount, vd) != (c["friday_call"], c["friday_action"], cents(c["friday_amount"]),
                                            c["friday_value_date"]):
            problems.append("%s %s: Friday %s %s %s %s, answer key %s %s %s %s" % (
                iid, ref, status, action, amount / 100, vd, c["friday_call"], c["friday_action"],
                c["friday_amount"], c["friday_value_date"]))
    others = sorted(r for r, x in friday.items() if r not in ags)
    if any(friday[r].get("addressee") == fund for r in others):
        problems.append("%s: a notice to the Fund names an agreement it does not have" % iid)
    if others != sorted(t["rejected"]):
        problems.append("%s: rejected notices %s, answer key %s" % (iid, others, t["rejected"]))


CHECKS4 = {"desk_week": check_desk_week4}


def main(argv):
    if len(argv) != 2:
        print(__doc__.strip())
        return 2
    run = argv[1]
    counts, problems = {}, []
    for row in rows(os.path.join(run, "private", "manifest.csv")):
        iid, family = row["instance_id"], row["task_type"]
        with open(os.path.join(run, "private", iid + ".json"), encoding="utf-8") as f:
            key = json.load(f)
        level = key.get("level", 1)
        label = family if level == 1 else "%s (level %d)" % (family, level)
        counts[label] = counts.get(label, 0) + 1
        checks = {1: CHECKS, 2: CHECKS2, 3: CHECKS3, 4: CHECKS4}[level]
        if family not in checks:
            problems.append("%s: unknown task family %s" % (iid, family))
            continue
        checks[family](iid, os.path.join(run, "public", iid), key, problems)
    print("Cross-checked: " + ", ".join("%s %d" % kv for kv in sorted(counts.items())))
    if problems:
        print("Problems: %d" % len(problems))
        for x in problems[:50]:
            print("  " + x)
        return 1
    print("Problems: 0. Every answer key was re-derived independently.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
