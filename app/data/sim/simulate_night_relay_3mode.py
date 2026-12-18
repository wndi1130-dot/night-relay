# -*- coding: utf-8 -*-
"""
NIGHT RELAY v2 — Deterministic 4-Mode Controlled Ablation, Dual-Track P&L & Threaded WAL Double-Entry Ledger Verification
Reads verified Seoul Open Data CSVs from 07_데이터/가공/ (produced by run_all.py)
and runs:
  1. Real-data corridor anchor loading (OA-22175 21-24h avg ticket 27,758 KRW & Seongsu OA-15572 benchmarks)
     wired directly into the synthetic simulation configuration.
  2. Exact HiGHS MILP (scipy.optimize.milp) 4-Mode Controlled Stepwise Ablation across 30 seeded nights x 100 exit parties = 3,000 requests
     with STRICT per-wave seat capacity constraints (Wave 0: 21:00-22:07, Wave 1: 22:08-23:15):
       - Mode 1 (`Mode1_Naive_Rating_QR_6pct`): Static 1:1 rating/distance referral QR (same 6% fee structure, no MILP/Gate/Kill-Switch)
       - Mode 2A (`Mode2A_MILP_NoGate_NoKill`): Wave-capacity MILP (raw GMV objective, Public Data Gate OFF, Kill-Switch OFF)
       - Mode 2B (`Mode2B_MILP_PublicDataGate_Only`): IDENTICAL raw GMV objective as Mode 2A, ONLY Seoul Public Data Gate ON
                 (OA-109/15334 last transit + OA-21285 congestion + >15m staleness hold), Kill-Switch OFF -> pure ablation of Public Data Gate!
       - Mode 3 (`Mode3_NIGHT_RELAY_v2_Full`): Wave-capacity MILP + Seoul Public Data Gate ON + Net-New objective + conservative
                 LCB95(q_hat) > q* Kill-Switch ON -> isolates incremental effect of Net-New objective & Kill-Switch on top of Mode 2B!
  3. Independent Target-Productivity Dual-Track P&L Verification (Zero 4.7x jump, explicit unit separation from simulation):
       - Stage 0 Pilot (20 stores, 100 individual-equivalent txns/day at 18,000 KRW -> 6.57억/yr GMV; fee-only -0.333억, +0.067억 with conditional PoC 0.40억)
       - Track A: Fixed per-store productivity (500 / 3,000 / 10,000 stores; BEP 514 stores at fixed 3.0억 / 556 stores linearly interpolated)
       - Track B: Network-density scale-up + stress scenario (enterprise license strictly separated)
       - Merchant breakeven q* = 0.06 / m sensitivity matrix (including q = 0.45 row directly)
  4. Real Multi-Threaded SQLite WAL Atomic Contention + Hold Expiry + Double-Entry (Debit/Credit) Idempotent Ledger,
     Partial Refund, Store-Mismatch Guard, 24h Sliding-Window Circular Collusion Guard, and Exact Integer Rounding Invariant Test.

All synthetic simulation behavioral inputs (acceptance prob, true net-new q, congestion prob, staleness prob) are explicitly labeled [설계 가정].
All Seoul baseline macro figures are read directly from 07_데이터/가공/ verified outputs [V].
"""

import os
import json
import sqlite3
import tempfile
import threading
from dataclasses import dataclass
from typing import List, Dict, Tuple
import numpy as np
import pandas as pd
from scipy.optimize import milp, LinearConstraint, Bounds
from scipy.sparse import lil_matrix

BASE = os.path.dirname(os.path.abspath(__file__))
MASTER_JSON = os.path.join(BASE, "master_summary.json")
DIST_CSV = os.path.join(BASE, "04b_commercial_districts_top_and_benchmark.csv")

OUT_SIM_CSV = os.path.join(BASE, "09_night_relay_3mode_sim.csv")
OUT_PNL_CSV = os.path.join(BASE, "10_night_relay_v2_pnl_matrix.csv")
OUT_Q_CSV = os.path.join(BASE, "10b_merchant_breakeven_sensitivity.csv")
OUT_AUDIT_JSON = os.path.join(BASE, "11_night_relay_v2_verification.json")


def load_seoul_anchors() -> Dict:
    with open(MASTER_JSON, "r", encoding="utf-8") as f:
        ms = json.load(f)
    dist = pd.read_csv(DIST_CSV)
    target_names = [
        "성수동카페거리", "성수역", "성수119안전센터",
        "동대문패션타운 관광특구", "을지로3가역", "을지로4가역",
        "사당1동먹자골목상점가(사당1동먹자골목)", "사당역 4번"
    ]
    sub = dist[dist["상권_코드_명"].isin(target_names)][
        ["상권_코드", "상권_코드_명", "상권_구분_코드_명", "stores_2025q4",
         "s_17_21_eok", "s_21_24_eok", "s_00_06_eok", "late_21_06_eok",
         "late_share_of_night_pct", "hourly_21_24_vs_17_21_pct", "yoy_late_pct"]
    ].to_dict(orient="records")
    return {
        "macro": ms["macro_sales_2025_oa22175"],
        "nonalcohol": ms["nonalcohol_vs_alcohol_2025"],
        "spatial": ms["spatial_3gu_vs_22gu"],
        "pilot_districts_real_oa15572": sub,
    }


@dataclass
class Store:
    sid: int
    name: str
    zone: str            # "seongsu_core" (congested risk), "seongsu_alley" (spare), "seongsu_fringe" (farther walk)
    category: str        # non-alcoholic priority vs pub
    seats_per_wave: int  # available spare seats per single time wave (NOT lumped across entire night!)
    ticket_krw: int      # per-person ticket anchored to OA-22175 21-24h benchmark
    margin_rate: float   # m_j
    stay_min: int        # expected stay d_j (minutes)
    walk_to_stn_min: int # walk to subway/night-bus w_{j,s}
    rating: float        # public map rating (for Mode 1 naive sort)
    base_q_true: float   # [설계 가정] ground-truth net-new probability for this store/sector
    est_q_obs: float     # [설계 가정] point estimate of RCT net-new rate
    est_q_lcb95: float   # [설계 가정] conservative 95% lower confidence bound LCB95(q_hat) used by Kill-Switch


def build_pilot_stores(avg_ticket_21_24_krw: float) -> List[Store]:
    """
    20-store Seongsu pilot corridor: 10 origin venues (restaurants/events) + 10 destination venues.
    Per-person destination ticket is anchored proportionally to verified OA-22175 21-24h average card ticket
    (avg_ticket_21_24_krw = 27,758 KRW, scaled by category multiplier 0.58~1.15).
    Separates congestion-risk store from Kill-Switch-risk store so Mode 2B (Gate only) and Mode 3 (+Kill-Switch)
    each have distinct, identifiable effects!
    """
    t = avg_ticket_21_24_krw  # 27,758 KRW from verified OA-22175
    def tk(mult: float) -> int:
        return int(round((t * mult) / 1000.0) * 1000)

    return [
        # Store 0: High-rating congested core cafe with healthy q (LCB95=0.31 > q*=0.1333)
        # -> Passes Kill-Switch, so ONLY OA-21285 Congestion Gate catches congestion violations here!
        Store(0, "성수 핫플카페 A (과밀핵심)", "seongsu_core", "카페·디저트", 6, tk(0.65), 0.45, 50, 7, 4.9, 0.38, 0.36, 0.31),
        # Store 1: High-rating popular pub (low net-new q=0.09 < q*=0.1429) -> caught by q* Kill-Switch!
        Store(1, "성수 인기펍 B (저순증·과밀)", "seongsu_core", "호프·주점", 8, tk(1.00), 0.42, 65, 8, 4.8, 0.09, 0.10, 0.06),
        # Store 2: Borderline alley cafe (point est 0.14 > q*=0.1333, but true q=0.11 & LCB95=0.09 <= q*)
        # -> Tests conservative LCB95 Kill-Switch under estimation noise!
        Store(2, "성수 경계형 카페 C (표본불안정)", "seongsu_alley", "카페·디저트", 10, tk(0.65), 0.45, 45, 5, 4.5, 0.11, 0.14, 0.09),
        # Stores 3-7: Non-alcoholic alley venues (spare capacity, high verified net-new)
        Store(3, "성수골목 디저트바 D", "seongsu_alley", "카페·디저트", 10, tk(0.79), 0.48, 50, 6, 4.6, 0.52, 0.50, 0.42),
        Store(4, "성수 심야독립서점·차 E", "seongsu_alley", "서적·문화", 10, tk(0.72), 0.45, 55, 5, 4.4, 0.62, 0.58, 0.49),
        Store(5, "성수 미니가죽공방 F", "seongsu_alley", "문화·체험", 8, tk(1.15), 0.52, 60, 6, 4.5, 0.65, 0.60, 0.51),
        Store(6, "성수 바이닐라운지 G", "seongsu_alley", "문화·여가", 12, tk(0.86), 0.48, 55, 7, 4.6, 0.50, 0.48, 0.40),
        Store(7, "성수 젤라또·티하우스 H", "seongsu_alley", "카페·디저트", 12, tk(0.58), 0.50, 40, 4, 4.3, 0.54, 0.51, 0.43),
        # Stores 8-9: Fringe venues (longer walk to station -> tight last-transit cutoff after 22:30)
        Store(8, "성수외곽 야간베이커리 I", "seongsu_fringe", "카페·디저트", 10, tk(0.68), 0.46, 50, 15, 4.7, 0.56, 0.54, 0.45),
        Store(9, "성수외곽 심야공방 J", "seongsu_fringe", "문화·체험", 8, tk(1.08), 0.50, 65, 16, 4.6, 0.60, 0.57, 0.48),
    ]


def run_4mode_ablation(anchors: Dict, n_nights: int = 30, parties_per_night: int = 100, seed: int = 20261207) -> Tuple[pd.DataFrame, Dict]:
    """
    4-Mode Controlled Stepwise Ablation across 30 seeded nights x 100 exit parties = 3,000 party requests (21:00 - 23:15).
    Enforces STRICT per-wave seat capacity (Wave 0: 21:00-22:07, Wave 1: 22:08-23:15) so a 6-seat store
    can NEVER hold more than 6 seats within the same time wave.
    """
    rng = np.random.default_rng(seed)
    avg_ticket_21_24 = float(anchors["macro"]["avg_ticket_21_24_krw"])  # [V] 27,758 KRW
    stores = build_pilot_stores(avg_ticket_21_24)
    n_s = len(stores)
    REF_FEE_RATE = 0.06  # 4% sender + 2% platform
    BUFFER_MIN = 10      # transfer/walk safety buffer
    WALK_PEN_KRW = 350.0 # IDENTICAL across Mode 2A, Mode 2B, and Mode 3!
    WAVE_SPLIT_MIN = 68  # Wave 0: [0, 67] (21:00-22:07), Wave 1: [68, 135] (22:08-23:15)

    results = []
    mode_names = [
        "Mode1_Naive_Rating_QR_6pct",
        "Mode2A_MILP_NoGate_NoKill",
        "Mode2B_MILP_PublicDataGate_Only",
        "Mode3_NIGHT_RELAY_v2_Full",
    ]

    for night in range(n_nights):
        exit_min = rng.integers(0, 136, size=parties_per_night)       # minutes after 21:00
        wave_id = (exit_min >= WAVE_SPLIT_MIN).astype(int)            # 0 or 1
        party_size = rng.choice([2, 3, 4], size=parties_per_night, p=[0.65, 0.20, 0.15])
        transit_cutoff = rng.choice([155, 170, 190, 215], size=parties_per_night, p=[0.30, 0.35, 0.20, 0.15])
        walk_origin = rng.integers(2, 11, size=(parties_per_night, n_s))
        affinity = np.clip(rng.uniform(0.32, 0.60, size=(parties_per_night, n_s)) - 0.015 * walk_origin, 0.18, 0.65)

        # Synthetic public data environment calibrated to peak/staleness discipline [설계 가정]
        core_congested = (exit_min <= 90) & (rng.random(parties_per_night) < 0.45)
        api_stale = rng.random(parties_per_night) < 0.06
        u_show = rng.random((parties_per_night, n_s))

        # Per-wave seat capacity (2 waves x n_s stores)
        wave_cap = np.array([s.seats_per_wave for s in stores], dtype=int)

        # Ground-truth feasibility masks per (i, j)
        transit_ok = np.zeros((parties_per_night, n_s), dtype=bool)
        for j, st in enumerate(stores):
            finish_at_stn = exit_min + walk_origin[:, j] + st.stay_min + st.walk_to_stn_min + BUFFER_MIN
            transit_ok[:, j] = finish_at_stn <= transit_cutoff

        congestion_violation_mat = np.zeros((parties_per_night, n_s), dtype=bool)
        for j, st in enumerate(stores):
            if st.zone == "seongsu_core":
                congestion_violation_mat[:, j] = core_congested

        # --- MODE 1: Naive Rating/Distance 1:1 Referral QR (same 6% fee, no MILP, no Gate, no Kill-Switch) ---
        # Recommends top-1 store by (rating - 0.04 * walk_origin) without per-wave capacity lock.
        used_seats_m1 = np.zeros((2, n_s), dtype=int)
        m1_overbooked = 0
        m1_transit_viol = 0
        m1_cong_viol = 0
        m1_stale_dispatched = 0
        m1_fulfilled = 0
        m1_gmv = 0.0
        m1_net_new = 0.0
        m1_profit = 0.0
        m1_cannibal = 0

        for i in range(parties_per_night):
            w = wave_id[i]
            scores = np.array([stores[j].rating - 0.04 * walk_origin[i, j] for j in range(n_s)])
            j = int(np.argmax(scores))
            if api_stale[i]:
                m1_stale_dispatched += 1
            # Log BOTH transit and congestion violations independently (no early skip of congestion count!)
            t_bad = not transit_ok[i, j]
            c_bad = bool(congestion_violation_mat[i, j])
            if t_bad:
                m1_transit_viol += 1
            if c_bad:
                m1_cong_viol += 1
            if t_bad:
                continue  # party drops out after realizing last train impossible
            if u_show[i, j] <= affinity[i, j]:
                if used_seats_m1[w, j] + party_size[i] > wave_cap[j]:
                    m1_overbooked += 1
                else:
                    used_seats_m1[w, j] += party_size[i]
                    m1_fulfilled += 1
                    st = stores[j]
                    rev = st.ticket_krw * party_size[i]
                    m1_gmv += rev
                    m1_net_new += rev * st.base_q_true
                    prof = rev * (st.base_q_true * st.margin_rate - REF_FEE_RATE)
                    m1_profit += prof
                    if prof < 0:
                        m1_cannibal += 1

        results.append({
            "night": night, "mode": mode_names[0],
            "requests": parties_per_night,
            "held_by_staleness": 0,
            "assigned": parties_per_night,
            "fulfilled_parties": m1_fulfilled,
            "overbooking_crashes": m1_overbooked,
            "transit_violations": m1_transit_viol,
            "congestion_violations": m1_cong_viol,
            "stale_dispatched": m1_stale_dispatched,
            "cannibal_loss_txns": m1_cannibal,
            "total_gmv_krw": m1_gmv,
            "verified_net_new_krw": m1_net_new,
            "merchant_true_profit_krw": m1_profit,
        })

        # --- Exact Per-Wave HiGHS MILP Solver for Modes 2A, 2B, 3 ---
        def solve_milp_mode(mode_label: str, use_public_gate: bool, use_net_new_and_killswitch: bool):
            n_vars = parties_per_night * n_s
            c_obj = np.zeros(n_vars)
            ub = np.ones(n_vars)
            held_stale = 0

            for i in range(parties_per_night):
                if use_public_gate and api_stale[i]:
                    held_stale += 1
                    ub[i * n_s:(i + 1) * n_s] = 0.0
                    continue
                for j, st in enumerate(stores):
                    idx = i * n_s + j
                    if use_public_gate:
                        if not transit_ok[i, j]:
                            ub[idx] = 0.0
                            continue
                        if congestion_violation_mat[i, j]:
                            ub[idx] = 0.0
                            continue
                    if use_net_new_and_killswitch:
                        # Conservative Kill-Switch: LCB95(q_hat) > r / m required
                        q_star = REF_FEE_RATE / st.margin_rate
                        if st.est_q_lcb95 <= q_star:
                            ub[idx] = 0.0
                            continue
                        exp_val = affinity[i, j] * st.est_q_obs * (st.ticket_krw * party_size[i])
                    else:
                        # IDENTICAL raw GMV objective for Mode 2A & Mode 2B (pure Public Data Gate ablation!)
                        exp_val = affinity[i, j] * (st.ticket_krw * party_size[i])
                    # Deterministic tie-breaking epsilon (1e-3 * j) prevents solver ambiguity
                    c_obj[idx] = -(exp_val - WALK_PEN_KRW * walk_origin[i, j] - 1e-3 * j)

            # Constraints:
            # 1) sum_j x_{i,j} <= 1 for each party i (parties_per_night rows)
            # 2) sum_{i in wave w} party_size[i] * x_{i,j} <= wave_cap[j] for each wave w in {0,1} and store j (2 * n_s rows)
            n_rows = parties_per_night + 2 * n_s
            A = lil_matrix((n_rows, n_vars), dtype=float)
            for i in range(parties_per_night):
                A[i, i * n_s:(i + 1) * n_s] = 1.0
            for i in range(parties_per_night):
                w = wave_id[i]
                for j in range(n_s):
                    A[parties_per_night + w * n_s + j, i * n_s + j] = float(party_size[i])

            rhs = np.concatenate([np.ones(parties_per_night), wave_cap.astype(float), wave_cap.astype(float)])
            res = milp(
                c=c_obj,
                integrality=np.ones(n_vars, dtype=int),
                bounds=Bounds(np.zeros(n_vars), ub),
                constraints=LinearConstraint(A.tocsc(), -np.inf, rhs),
                options={"time_limit": 5.0},
            )
            if not res.success or res.x is None:
                raise RuntimeError(f"MILP failed on night={night}, mode={mode_label}: {res.message}")
            x = np.round(res.x).astype(int).reshape((parties_per_night, n_s))

            assigned_cnt = int(x.sum())
            overbooked = 0
            transit_viol = 0
            cong_viol = 0
            stale_disp = 0
            fulfilled = 0
            gmv = 0.0
            net_new_gmv = 0.0
            merchant_prof = 0.0
            cannibal_loss = 0

            seats_used = np.zeros((2, n_s), dtype=int)
            for i in range(parties_per_night):
                js = np.where(x[i] == 1)[0]
                if len(js) == 0:
                    continue
                j = int(js[0])
                w = wave_id[i]
                seats_used[w, j] += party_size[i]
                if api_stale[i]:
                    stale_disp += 1
                t_bad = not transit_ok[i, j]
                c_bad = bool(congestion_violation_mat[i, j])
                if t_bad:
                    transit_viol += 1
                if c_bad:
                    cong_viol += 1
                if t_bad:
                    continue
                if u_show[i, j] <= affinity[i, j]:
                    fulfilled += 1
                    st = stores[j]
                    rev = st.ticket_krw * party_size[i]
                    gmv += rev
                    net_new_gmv += rev * st.base_q_true
                    prof = rev * (st.base_q_true * st.margin_rate - REF_FEE_RATE)
                    merchant_prof += prof
                    if prof < 0:
                        cannibal_loss += 1

            assert np.all(seats_used <= wave_cap[None, :]), f"Per-wave capacity violated in {mode_label}!"
            return {
                "night": night,
                "mode": mode_label,
                "requests": parties_per_night,
                "held_by_staleness": held_stale,
                "assigned": assigned_cnt,
                "fulfilled_parties": fulfilled,
                "overbooking_crashes": overbooked,
                "transit_violations": transit_viol,
                "congestion_violations": cong_viol,
                "stale_dispatched": stale_disp,
                "cannibal_loss_txns": cannibal_loss,
                "total_gmv_krw": gmv,
                "verified_net_new_krw": net_new_gmv,
                "merchant_true_profit_krw": merchant_prof,
            }

        results.append(solve_milp_mode(mode_names[1], use_public_gate=False, use_net_new_and_killswitch=False))
        results.append(solve_milp_mode(mode_names[2], use_public_gate=True,  use_net_new_and_killswitch=False))
        results.append(solve_milp_mode(mode_names[3], use_public_gate=True,  use_net_new_and_killswitch=True))

    df = pd.DataFrame(results)
    agg = df.groupby("mode", sort=False).agg(
        nights=("night", "count"),
        total_requests=("requests", "sum"),
        held_by_staleness=("held_by_staleness", "sum"),
        total_assigned=("assigned", "sum"),
        total_fulfilled=("fulfilled_parties", "sum"),
        overbooking_crashes=("overbooking_crashes", "sum"),
        transit_violations=("transit_violations", "sum"),
        congestion_violations=("congestion_violations", "sum"),
        stale_dispatched=("stale_dispatched", "sum"),
        cannibal_loss_txns=("cannibal_loss_txns", "sum"),
        avg_nightly_gmv_krw=("total_gmv_krw", "mean"),
        avg_nightly_net_new_krw=("verified_net_new_krw", "mean"),
        avg_nightly_merchant_profit_krw=("merchant_true_profit_krw", "mean"),
        total_30n_net_new_krw=("verified_net_new_krw", "sum"),
        total_30n_merchant_profit_krw=("merchant_true_profit_krw", "sum"),
    ).reset_index()

    def safe_lift_pct(num: float, den: float) -> float:
        if abs(den) < 1e-9:
            return 0.0
        return round((num / den - 1.0) * 100.0, 2)

    m2a = agg.loc[agg["mode"] == mode_names[1]].iloc[0]
    m2b = agg.loc[agg["mode"] == mode_names[2]].iloc[0]
    m3  = agg.loc[agg["mode"] == mode_names[3]].iloc[0]

    lifts = {
        "m2b_vs_m2a_pure_gate_net_new_lift_pct": safe_lift_pct(m2b["total_30n_net_new_krw"], m2a["total_30n_net_new_krw"]),
        "m2b_vs_m2a_pure_gate_profit_lift_pct": safe_lift_pct(m2b["total_30n_merchant_profit_krw"], m2a["total_30n_merchant_profit_krw"]),
        "m3_vs_m2b_killswitch_net_new_lift_pct": safe_lift_pct(m3["total_30n_net_new_krw"], m2b["total_30n_net_new_krw"]),
        "m3_vs_m2b_killswitch_profit_lift_pct": safe_lift_pct(m3["total_30n_merchant_profit_krw"], m2b["total_30n_merchant_profit_krw"]),
        "m3_vs_m2a_total_net_new_lift_pct": safe_lift_pct(m3["total_30n_net_new_krw"], m2a["total_30n_net_new_krw"]),
        "m3_vs_m2a_total_profit_lift_pct": safe_lift_pct(m3["total_30n_merchant_profit_krw"], m2a["total_30n_merchant_profit_krw"]),
        "m3_overbooking_crashes": int(m3["overbooking_crashes"]),
        "m3_transit_violations": int(m3["transit_violations"]),
        "m3_congestion_violations": int(m3["congestion_violations"]),
        "m3_cannibal_loss_txns": int(m3["cannibal_loss_txns"]),
        "m3_held_by_staleness": int(m3["held_by_staleness"]),
        "seoul_anchor_avg_ticket_21_24_krw": avg_ticket_21_24,
    }

    agg.to_csv(OUT_SIM_CSV, index=False, encoding="utf-8-sig")
    return agg, lifts


def build_dual_track_pnl() -> Tuple[pd.DataFrame, pd.DataFrame, Dict]:
    """
    Independent Target Unit-Economics & Dual-Track P&L Scenario [설계 가정].
    Explicitly separated from the 30-night synthetic party simulation:
      - Unit: individual-equivalent settled transaction (18,000 KRW; ~2.5 pax party = 45,000 KRW).
      - Track A: Fixed 5 individual-equivalent txns / participating store / day -> 3,285만 KRW/store/yr (ZERO jump).
      - Track B: Network-density scale-up + stress scenario.
      - Enterprise / PoC license strictly separated from 2% platform fee.
    """
    rows = []
    scenarios = [
        ("Pilot",              "Stage0_20점포_단일골목실증",  20,    20, 0.25, 18000, 0.45, 40, 0.45, 0.40),
        ("Track_A_FixedStore", "A1_500점포_고정생산성",      500,   20, 0.25, 18000, 0.45, 40, 3.00, 0.00),
        ("Track_A_FixedStore", "A2_3000점포_고정생산성",     3000,  20, 0.25, 18000, 0.45, 40, 14.00, 3.00),
        ("Track_A_FixedStore", "A3_10000점포_고정생산성",    10000, 20, 0.25, 18000, 0.45, 40, 38.00, 10.00),
        ("Track_B_DensityUp",  "B1_500점포_스트레스(보수)",  500,   20, 0.15, 15000, 0.30, 40, 3.00, 0.00),
        ("Track_B_DensityUp",  "B2_3000점포_밀도확장",       3000,  25, 0.30, 18000, 0.50, 40, 18.00, 5.00),
        ("Track_B_DensityUp",  "B3_10000점포_전역밀도",      10000, 30, 0.35, 18000, 0.50, 40, 45.00, 15.00),
    ]
    for track, stage, stores, exp_d, h, v, q, vc, fc_eok, lic_eok in scenarios:
        daily_txns = stores * exp_d * h
        annual_txns = daily_txns * 365
        annual_gmv_krw = annual_txns * v
        gmv_per_store_man = (annual_gmv_krw / stores) / 1e4
        annual_gmv_eok = annual_gmv_krw / 1e8
        annual_net_new_eok = annual_gmv_eok * q
        fee_2pct_eok = annual_gmv_eok * 0.02
        var_cost_eok = (annual_txns * vc) / 1e8
        op_profit_fee_only_eok = fee_2pct_eok - var_cost_eok - fc_eok
        op_profit_with_lic_eok = op_profit_fee_only_eok + lic_eok
        rows.append({
            "track": track,
            "stage": stage,
            "stores": stores,
            "exp_per_store_day": exp_d,
            "hop_rate": h,
            "ticket_krw": v,
            "net_new_q": q,
            "daily_fulfilled_txns": round(daily_txns, 1),
            "gmv_per_store_yr_manwon": round(gmv_per_store_man, 1),
            "annual_gmv_eok": round(annual_gmv_eok, 2),
            "annual_net_new_eok": round(annual_net_new_eok, 2),
            "platform_fee_2pct_eok": round(fee_2pct_eok, 3),
            "enterprise_license_eok_sep": round(lic_eok, 2),
            "var_cost_eok": round(var_cost_eok, 3),
            "fixed_cost_eok": round(fc_eok, 2),
            "op_profit_fee_only_eok": round(op_profit_fee_only_eok, 3),
            "op_profit_with_lic_eok": round(op_profit_with_lic_eok, 3),
        })

    pnl_df = pd.DataFrame(rows)
    assert abs(pnl_df.loc[pnl_df["stage"] == "Stage0_20점포_단일골목실증", "annual_gmv_eok"].iloc[0] - 6.57) < 0.01
    ta = pnl_df[pnl_df["track"] == "Track_A_FixedStore"]["gmv_per_store_yr_manwon"].unique()
    assert len(ta) == 1 and abs(ta[0] - 3285.0) < 0.1
    pnl_df.to_csv(OUT_PNL_CSV, index=False, encoding="utf-8-sig")

    # Compute exact BEP metrics for Track A
    cm_per_store_yr = 5 * 365 * (18000 * 0.02 - 40)  # 584,000 KRW/store/yr
    bep_fixed_3eok = int(np.ceil(300_000_000 / cm_per_store_yr))  # 514 stores
    # Linear fixed cost interpolation between A1 (500, 3.0억) and A2 (3000, 14.0억):
    # FC(N) = 3.0e8 + (11.0e8 / 2500) * (N - 500) = 0.8e8 + 440,000 * N
    # Solve 584,000 * N = 80,000,000 + 440,000 * N => 144,000 * N = 80,000,000 => N = 555.56 -> 556 stores
    bep_linear_fc = int(np.ceil(80_000_000 / (cm_per_store_yr - 440_000)))  # 556 stores
    bep_meta = {
        "track_a_cm_per_store_yr_krw": int(cm_per_store_yr),
        "bep_stores_at_fixed_3eok": bep_fixed_3eok,
        "bep_stores_linear_fc_interp": bep_linear_fc,
    }

    # Merchant Breakeven Sensitivity Matrix (includes q = 0.45 directly!)
    q_rows = []
    for m in [0.35, 0.40, 0.45, 0.50, 0.55]:
        q_star = 0.06 / m
        for q in [0.10, 0.15, 0.25, 0.35, 0.45, 0.50]:
            net_prof = 18000 * (q * m - 0.06)
            q_rows.append({
                "margin_rate_m": m,
                "breakeven_q_star_pct": round(q_star * 100.0, 2),
                "realized_net_new_q": q,
                "dest_merchant_net_profit_krw": round(net_prof, 1),
                "kill_switch_state": "ACTIVE" if q > q_star else "AUTO_PAUSED",
            })
    q_df = pd.DataFrame(q_rows)
    q_df.to_csv(OUT_Q_CSV, index=False, encoding="utf-8-sig")
    return pnl_df, q_df, bep_meta


def split_fees_exact_krw(amount_krw: int) -> Tuple[int, int, int]:
    """Exact integer KRW split guaranteeing sender_4 + platform_2 == total_6 with 0-won rounding drift."""
    total_6 = int(round(amount_krw * 0.06))
    sender_4 = int(round(amount_krw * 0.04))
    plat_2 = total_6 - sender_4
    return total_6, sender_4, plat_2


def test_atomic_ledger_and_idempotency() -> Dict:
    """
    Real file-backed SQLite WAL multi-threaded & double-entry ledger verification proving:
      1. True parallel multi-thread contention via threading.Barrier(2) + two independent WAL connections (BEGIN IMMEDIATE):
         2 threads race simultaneously for the last 2 seats -> exactly 1 wins, 1 blocked, remaining == 0.
      2. Negative / zero seat injection rejected (`CHECK(party_size > 0)` + input validation).
      3. 15-minute hold expiry & automatic seat release back to capacity_slots.
      4. True double-entry journal (`journal_lines`: debit DEST_MERCHANT_PAYABLE == credit SENDER_RECEIVABLE + PLATFORM_REVENUE)
         with exact integer rounding (total_6 == sender_4 + platform_2) and explicit idempotency-key dedupe.
      5. Partial refund + cumulative over-refund rejection + original store-pair verification + orphan refund rejection.
      6. 24-hour sliding-window circular collusion guard (blocked within 24h, allowed normally after 24h+1s).
    """
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = os.path.join(tmpdir, "night_relay_wal_v2.db")

        def open_conn() -> sqlite3.Connection:
            c = sqlite3.connect(db_path, timeout=5.0, isolation_level=None, check_same_thread=False)
            c.execute("PRAGMA journal_mode=WAL;")
            c.execute("PRAGMA busy_timeout=5000;")
            return c

        init_c = open_conn()
        init_c.executescript("""
            CREATE TABLE capacity_slots (
                slot_id TEXT PRIMARY KEY,
                store_id TEXT NOT NULL,
                seats_available INTEGER NOT NULL CHECK (seats_available >= 0)
            );
            CREATE TABLE reservations (
                res_id TEXT PRIMARY KEY,
                slot_id TEXT NOT NULL,
                party_size INTEGER NOT NULL CHECK (party_size > 0),
                status TEXT NOT NULL CHECK (status IN ('HELD', 'CHECKED_IN', 'EXPIRED', 'CANCELLED')),
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL
            );
            CREATE TABLE settlement_events (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                idempotency_key TEXT UNIQUE NOT NULL,
                order_id TEXT NOT NULL,
                sender_store TEXT NOT NULL,
                dest_store TEXT NOT NULL,
                event_type TEXT NOT NULL CHECK (event_type IN ('ACCRUE', 'REFUND')),
                amount_krw INTEGER NOT NULL CHECK (amount_krw > 0),
                total_fee_krw INTEGER NOT NULL,
                sender_fee_krw INTEGER NOT NULL,
                platform_fee_krw INTEGER NOT NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE journal_lines (
                line_id INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id INTEGER NOT NULL REFERENCES settlement_events(event_id),
                account TEXT NOT NULL,
                debit_krw INTEGER NOT NULL CHECK (debit_krw >= 0),
                credit_krw INTEGER NOT NULL CHECK (credit_krw >= 0)
            );
            CREATE TABLE collusion_hold_queue (
                hold_id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id TEXT UNIQUE NOT NULL,
                sender_store TEXT NOT NULL,
                dest_store TEXT NOT NULL,
                reason TEXT NOT NULL,
                created_at INTEGER NOT NULL
            );
        """)
        init_c.execute("INSERT INTO capacity_slots VALUES ('SLOT_C_2130', 'STORE_C', 2)")
        init_c.close()

        def try_atomic_hold(res_id: str, slot_id: str, seats: int, now_ts: int, ttl_sec: int = 900) -> str:
            if seats <= 0:
                return "REJECTED_INVALID_SEATS"
            c = open_conn()
            try:
                cur = c.cursor()
                cur.execute("BEGIN IMMEDIATE")
                cur.execute(
                    "UPDATE capacity_slots SET seats_available = seats_available - ? WHERE slot_id = ? AND seats_available >= ?",
                    (seats, slot_id, seats)
                )
                if cur.rowcount == 1:
                    cur.execute(
                        "INSERT INTO reservations VALUES (?, ?, ?, 'HELD', ?, ?)",
                        (res_id, slot_id, seats, now_ts, now_ts + ttl_sec)
                    )
                    cur.execute("COMMIT")
                    return "HELD"
                cur.execute("ROLLBACK")
                return "SOLD_OUT"
            except Exception:
                c.execute("ROLLBACK")
                raise
            finally:
                c.close()

        def release_expired_holds(now_ts: int) -> int:
            c = open_conn()
            try:
                cur = c.cursor()
                cur.execute("BEGIN IMMEDIATE")
                rows = cur.execute(
                    "SELECT res_id, slot_id, party_size FROM reservations WHERE status='HELD' AND expires_at <= ?",
                    (now_ts,)
                ).fetchall()
                for rid, sid, sz in rows:
                    cur.execute("UPDATE reservations SET status='EXPIRED' WHERE res_id=?", (rid,))
                    cur.execute("UPDATE capacity_slots SET seats_available = seats_available + ? WHERE slot_id=?", (sz, sid))
                cur.execute("COMMIT")
                return len(rows)
            finally:
                c.close()

        # 1. Negative seat injection test
        neg_res = try_atomic_hold("RES_NEG", "SLOT_C_2130", -2, now_ts=1_700_000_000)
        assert neg_res == "REJECTED_INVALID_SEATS"

        # 2. True parallel multi-thread contention test via Barrier(2)
        barrier = threading.Barrier(2)
        thread_outcomes = {}

        def racer(rid: str):
            barrier.wait()
            thread_outcomes[rid] = try_atomic_hold(rid, "SLOT_C_2130", 2, now_ts=1_700_000_000, ttl_sec=900)

        t1 = threading.Thread(target=racer, args=("RES_001",))
        t2 = threading.Thread(target=racer, args=("RES_002",))
        t1.start(); t2.start()
        t1.join(); t2.join()

        c_chk = open_conn()
        rem_during_hold = c_chk.execute("SELECT seats_available FROM capacity_slots WHERE slot_id='SLOT_C_2130'").fetchone()[0]
        assert sorted(thread_outcomes.values()) == ["HELD", "SOLD_OUT"], f"Parallel contention failed: {thread_outcomes}"
        assert rem_during_hold == 0

        # 3. 15-minute hold expiry releases seats back to 2
        expired_cnt = release_expired_holds(now_ts=1_700_000_901)
        rem_after_expiry = c_chk.execute("SELECT seats_available FROM capacity_slots WHERE slot_id='SLOT_C_2130'").fetchone()[0]
        assert expired_cnt == 1 and rem_after_expiry == 2

        # 4. Double-Entry Idempotent Ledger + Partial Refund + 24h Sliding Window Collusion Guard
        def post_settlement(idem_key: str, order_id: str, sender: str, dest: str, etype: str, amount_krw: int, now_ts: int) -> str:
            if amount_krw <= 0:
                return "REJECTED_INVALID_AMOUNT"
            if sender == dest:
                return "REJECTED_SELF_REFERRAL"
            c = open_conn()
            try:
                cur = c.cursor()
                cur.execute("BEGIN IMMEDIATE")
                # Explicit idempotency check (does NOT conflate other IntegrityErrors!)
                if cur.execute("SELECT 1 FROM settlement_events WHERE idempotency_key=?", (idem_key,)).fetchone():
                    cur.execute("ROLLBACK")
                    return "DUPLICATE_IGNORED"

                if etype == "ACCRUE":
                    if cur.execute("SELECT 1 FROM settlement_events WHERE order_id=? AND event_type='ACCRUE'", (order_id,)).fetchone():
                        cur.execute("ROLLBACK")
                        return "REJECTED_ALREADY_ACCRUED"
                    # 24-hour (86,400s) sliding-window circular collusion check
                    recip = cur.execute(
                        "SELECT COUNT(*) FROM settlement_events WHERE sender_store=? AND dest_store=? AND event_type='ACCRUE' AND created_at >= ?",
                        (dest, sender, now_ts - 86400)
                    ).fetchone()[0]
                    if recip > 0:
                        cur.execute(
                            "INSERT OR IGNORE INTO collusion_hold_queue (order_id, sender_store, dest_store, reason, created_at) VALUES (?, ?, ?, 'RECIPROCAL_LOOP_24H', ?)",
                            (order_id, sender, dest, now_ts)
                        )
                        cur.execute("COMMIT")
                        return "HELD_RECIPROCAL_LOOP_24H"

                    tot6, s4, p2 = split_fees_exact_krw(amount_krw)
                    cur.execute(
                        "INSERT INTO settlement_events (idempotency_key, order_id, sender_store, dest_store, event_type, amount_krw, total_fee_krw, sender_fee_krw, platform_fee_krw, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (idem_key, order_id, sender, dest, etype, amount_krw, tot6, s4, p2, now_ts)
                    )
                    eid = cur.lastrowid
                    # True balanced double-entry lines: DR DEST_MERCHANT_PAYABLE == CR SENDER_RECEIVABLE + CR PLATFORM_REVENUE
                    cur.execute("INSERT INTO journal_lines (event_id, account, debit_krw, credit_krw) VALUES (?,?,?,0)", (eid, f"PAYABLE:{dest}", tot6))
                    cur.execute("INSERT INTO journal_lines (event_id, account, debit_krw, credit_krw) VALUES (?,?,0,?)", (eid, f"RECEIVABLE:{sender}", s4))
                    cur.execute("INSERT INTO journal_lines (event_id, account, debit_krw, credit_krw) VALUES (?,?,0,?)", (eid, "REVENUE:PLATFORM", p2))
                    cur.execute("COMMIT")
                    return "POSTED"

                elif etype == "REFUND":
                    orig = cur.execute(
                        "SELECT sender_store, dest_store, amount_krw, total_fee_krw, sender_fee_krw, platform_fee_krw FROM settlement_events WHERE order_id=? AND event_type='ACCRUE'",
                        (order_id,)
                    ).fetchone()
                    if orig is None:
                        cur.execute("ROLLBACK")
                        return "REJECTED_NO_ACCRUE"
                    o_sender, o_dest, o_amt, o_tot6, o_s4, o_p2 = orig
                    if o_sender != sender or o_dest != dest:
                        cur.execute("ROLLBACK")
                        return "REJECTED_STORE_MISMATCH"
                    prev_ref = cur.execute(
                        "SELECT COALESCE(SUM(amount_krw),0), COALESCE(SUM(total_fee_krw),0), COALESCE(SUM(sender_fee_krw),0), COALESCE(SUM(platform_fee_krw),0) FROM settlement_events WHERE order_id=? AND event_type='REFUND'",
                        (order_id,)
                    ).fetchone()
                    if prev_ref[0] + amount_krw > o_amt:
                        cur.execute("ROLLBACK")
                        return "REJECTED_OVER_REFUND"
                    # Exact cumulative-difference rounding so full refund ALWAYS zeros out to 0 KRW!
                    if prev_ref[0] + amount_krw == o_amt:
                        tot6 = o_tot6 - prev_ref[1]
                        s4 = o_s4 - prev_ref[2]
                        p2 = o_p2 - prev_ref[3]
                    else:
                        tot6, s4, p2 = split_fees_exact_krw(amount_krw)
                    cur.execute(
                        "INSERT INTO settlement_events (idempotency_key, order_id, sender_store, dest_store, event_type, amount_krw, total_fee_krw, sender_fee_krw, platform_fee_krw, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (idem_key, order_id, sender, dest, etype, amount_krw, tot6, s4, p2, now_ts)
                    )
                    eid = cur.lastrowid
                    # Exact inverse double-entry lines: DR SENDER_RECEIVABLE + DR PLATFORM_REVENUE == CR DEST_MERCHANT_PAYABLE
                    cur.execute("INSERT INTO journal_lines (event_id, account, debit_krw, credit_krw) VALUES (?,?,?,0)", (eid, f"RECEIVABLE:{sender}", s4))
                    cur.execute("INSERT INTO journal_lines (event_id, account, debit_krw, credit_krw) VALUES (?,?,?,0)", (eid, "REVENUE:PLATFORM", p2))
                    cur.execute("INSERT INTO journal_lines (event_id, account, debit_krw, credit_krw) VALUES (?,?,0,?)", (eid, f"PAYABLE:{dest}", tot6))
                    cur.execute("COMMIT")
                    return "POSTED"
                else:
                    cur.execute("ROLLBACK")
                    return "REJECTED_INVALID_TYPE"
            finally:
                c.close()

        t0 = 1_700_000_000
        # Payment + duplicate webhook
        r_pay1 = post_settlement("PAY:ORD_9001", "ORD_9001", "STORE_A", "STORE_C", "ACCRUE", 18000, t0)
        r_pay2 = post_settlement("PAY:ORD_9001", "ORD_9001", "STORE_A", "STORE_C", "ACCRUE", 18000, t0 + 1)
        assert r_pay1 == "POSTED" and r_pay2 == "DUPLICATE_IGNORED"

        # 24h sliding-window collusion guard: within 24h blocked, after 24h+1s allowed!
        r_coll_in = post_settlement("PAY:ORD_COLL_IN", "ORD_COLL_IN", "STORE_C", "STORE_A", "ACCRUE", 18000, t0 + 3600)
        r_coll_out = post_settlement("PAY:ORD_COLL_OUT", "ORD_COLL_OUT", "STORE_C", "STORE_A", "ACCRUE", 18000, t0 + 86401)
        assert r_coll_in == "HELD_RECIPROCAL_LOOP_24H" and r_coll_out == "POSTED"

        # Orphan refund & forged store-pair refund rejected
        r_orphan = post_settlement("REF:ORD_NONE", "ORD_NONE", "STORE_A", "STORE_C", "REFUND", 1000, t0 + 10)
        r_mismatch = post_settlement("REF:ORD_9001_BAD", "ORD_9001", "STORE_X", "STORE_C", "REFUND", 1000, t0 + 10)
        assert r_orphan == "REJECTED_NO_ACCRUE" and r_mismatch == "REJECTED_STORE_MISMATCH"

        # Partial refund (1,000 -> 40/20) + remaining refund (17,000 -> 680/340) + over-refund rejected!
        r_part1 = post_settlement("REF:ORD_9001_P1", "ORD_9001", "STORE_A", "STORE_C", "REFUND", 1000, t0 + 20)
        r_part1_dup = post_settlement("REF:ORD_9001_P1", "ORD_9001", "STORE_A", "STORE_C", "REFUND", 1000, t0 + 21)
        r_over = post_settlement("REF:ORD_9001_OVER", "ORD_9001", "STORE_A", "STORE_C", "REFUND", 17500, t0 + 22)
        r_part2 = post_settlement("REF:ORD_9001_P2", "ORD_9001", "STORE_A", "STORE_C", "REFUND", 17000, t0 + 23)
        r_extra = post_settlement("REF:ORD_9001_EXTRA", "ORD_9001", "STORE_A", "STORE_C", "REFUND", 100, t0 + 24)
        assert r_part1 == "POSTED" and r_part1_dup == "DUPLICATE_IGNORED"
        assert r_over == "REJECTED_OVER_REFUND" and r_part2 == "POSTED" and r_extra == "REJECTED_OVER_REFUND"

        # Verify Double-Entry Trial Balance (Total Debit == Total Credit across ALL journal_lines)
        # AND net balance on ORD_9001 == 0 across all accounts!
        tot_dr, tot_cr = c_chk.execute("SELECT SUM(debit_krw), SUM(credit_krw) FROM journal_lines").fetchone()
        ord9001_net = c_chk.execute("""
            SELECT jl.account, SUM(jl.credit_krw) - SUM(jl.debit_krw)
            FROM journal_lines jl
            JOIN settlement_events se ON jl.event_id = se.event_id
            WHERE se.order_id = 'ORD_9001'
            GROUP BY jl.account
        """).fetchall()
        assert tot_dr == tot_cr and tot_dr > 0, f"Trial balance mismatch: DR={tot_dr}, CR={tot_cr}"
        assert all(net == 0 for _, net in ord9001_net), f"ORD_9001 not zeroed after partial+final refund: {ord9001_net}"

        c_chk.close()
        return {
            "wal_parallel_threaded_contention": thread_outcomes,
            "negative_seat_rejected": neg_res,
            "seats_during_hold": rem_during_hold,
            "expired_holds_released": expired_cnt,
            "seats_after_15m_expiry": rem_after_expiry,
            "payment_first": r_pay1,
            "payment_duplicate_ignored": r_pay2,
            "collusion_within_24h": r_coll_in,
            "normal_reverse_after_24h": r_coll_out,
            "orphan_refund_rejected": r_orphan,
            "store_mismatch_refund_rejected": r_mismatch,
            "partial_refund_1000": r_part1,
            "partial_refund_duplicate": r_part1_dup,
            "over_refund_rejected": r_over,
            "final_refund_17000": r_part2,
            "post_full_refund_rejected": r_extra,
            "double_entry_trial_balance_krw": {"total_debit": tot_dr, "total_credit": tot_cr, "balanced": tot_dr == tot_cr},
            "ord9001_net_balance_after_full_refund": dict(ord9001_net),
            "all_invariants_passed": True,
        }


def main():
    anchors = load_seoul_anchors()
    sim_df, lifts = run_4mode_ablation(anchors, n_nights=30, parties_per_night=100, seed=20261207)
    pnl_df, q_df, bep_meta = build_dual_track_pnl()
    ledger_audit = test_atomic_ledger_and_idempotency()

    payload = {
        "script": "07_데이터/가공/simulate_night_relay_3mode.py",
        "deterministic_seed": 20261207,
        "seoul_verified_anchors": anchors,
        "simulation_4mode_ablation": sim_df.to_dict(orient="records"),
        "simulation_lifts": lifts,
        "dual_track_pnl": pnl_df.to_dict(orient="records"),
        "track_a_bep_meta": bep_meta,
        "merchant_breakeven_q_star_m45_pct": round((0.06 / 0.45) * 100.0, 2),
        "ledger_and_concurrency_audit": ledger_audit,
    }
    with open(OUT_AUDIT_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print("=== 1. 4-MODE CONTROLLED ABLATION (30 nights x 100 parties = 3,000 requests, per-wave cap) ===")
    print(sim_df[["mode", "held_by_staleness", "total_fulfilled", "overbooking_crashes",
                  "transit_violations", "congestion_violations", "cannibal_loss_txns",
                  "avg_nightly_net_new_krw", "avg_nightly_merchant_profit_krw"]].to_string(index=False))
    print("\n=== STEPWISE ABLATION LIFTS ===", json.dumps(lifts, ensure_ascii=False))
    print("\n=== 2. DUAL-TRACK P&L & BEP ===", json.dumps(bep_meta, ensure_ascii=False))
    print(pnl_df[["stage", "stores", "gmv_per_store_yr_manwon", "annual_gmv_eok",
                  "annual_net_new_eok", "platform_fee_2pct_eok", "enterprise_license_eok_sep",
                  "fixed_cost_eok", "op_profit_fee_only_eok", "op_profit_with_lic_eok"]].to_string(index=False))
    print("\n=== 3. THREADED WAL & DOUBLE-ENTRY AUDIT ===")
    print(json.dumps(ledger_audit, ensure_ascii=False))
    print("\nSAVED:", OUT_SIM_CSV, OUT_PNL_CSV, OUT_Q_CSV, OUT_AUDIT_JSON)


if __name__ == "__main__":
    main()
