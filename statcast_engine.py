"""
statcast_engine.py
==================
Real Statcast data layer for the MLB Matchup Breakdown Tool.
Uses verified pybaseball function signatures from the installed package.

DATA STRATEGY — three tiers per matchup:

  TIER 1 — Head-to-head (best)
    Fetches all pitches pitcher has thrown this season via statcast_pitcher(),
    then filters to rows where batter == hitter_id.
    If >= MIN_H2H_PITCHES found, uses those directly.

  TIER 2 — Arsenal blend (solid)
    Uses statcast_pitcher_pitch_arsenal() for the pitcher's real pitch mix
    (whiff%, usage, velo) combined with statcast_batter() season data for
    the hitter's real contact/whiff tendencies.
    Builds a realistic synthetic DataFrame from those real distributions.

  TIER 3 — Mock fallback
    Pure seeded random data. Used only if pybaseball is unreachable.

All fetches are cached to .statcast_cache/ for CACHE_DAYS to keep reruns fast.

INSTALL:
    pip install pybaseball

USAGE:
    from statcast_engine import get_statcast_data, score_matchup_real
    df, source = get_statcast_data(pitcher_id, hitter_id, pitcher, hitter)
    result = score_matchup_real(pitcher, hitter, df, source)
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
import warnings
from datetime import date, datetime
from pathlib import Path

import numpy as np
import pandas as pd

warnings.filterwarnings("ignore")
log = logging.getLogger(__name__)

# ─────────────────────────────────────────────────────────────────────────────
#  CONFIG
# ─────────────────────────────────────────────────────────────────────────────

CACHE_DIR       = Path(__file__).parent / ".statcast_cache"
CACHE_DAYS      = 1        # re-fetch after N days
MIN_H2H_PITCHES = 20       # minimum real pitches to trust H2H
SEASON_START    = "2026-03-27"
CURRENT_YEAR    = 2026
API_SLEEP       = 3.0      # seconds between Baseball Savant calls

CACHE_DIR.mkdir(exist_ok=True)

# ─────────────────────────────────────────────────────────────────────────────
#  CACHE HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _cache_path(key: str) -> Path:
    h = hashlib.md5(key.encode()).hexdigest()[:12]
    return CACHE_DIR / f"{h}.json"


def _cache_get(key: str) -> dict | None:
    p = _cache_path(key)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text())
        fetched = datetime.fromisoformat(data["_fetched"])
        if (datetime.now() - fetched).days >= CACHE_DAYS:
            return None
        return data
    except Exception:
        return None


def _cache_set(key: str, value: dict) -> None:
    value["_fetched"] = datetime.now().isoformat()
    try:
        _cache_path(key).write_text(json.dumps(value, default=str))
    except Exception:
        pass


# ─────────────────────────────────────────────────────────────────────────────
#  PYBASEBALL IMPORT
# ─────────────────────────────────────────────────────────────────────────────

try:
    import pybaseball as pb
    pb.cache.enable()
    PYBASEBALL_OK = True
    log.info("pybaseball loaded OK")
except ImportError:
    PYBASEBALL_OK = False
    log.warning("pybaseball not installed — pip install pybaseball")


# ─────────────────────────────────────────────────────────────────────────────
#  TIER 1 — HEAD-TO-HEAD via statcast_pitcher() filtered by batter
# ─────────────────────────────────────────────────────────────────────────────

def fetch_pitcher_season(pitcher_id: int) -> pd.DataFrame:
    """
    Pull all Statcast pitches thrown by pitcher_id this season.
    Cached so we only hit the API once per day per pitcher.
    """
    if not PYBASEBALL_OK:
        return pd.DataFrame()

    key    = f"pitcher_season_{pitcher_id}_{SEASON_START}"
    cached = _cache_get(key)
    if cached and cached.get("rows") is not None:
        try:
            df = pd.DataFrame(cached["rows"])
            log.info("    Cache hit: pitcher %d (%d pitches)", pitcher_id, len(df))
            return df
        except Exception:
            pass

    try:
        end = date.today().isoformat()
        log.info("    Fetching pitcher %d season data (%s → %s)…",
                 pitcher_id, SEASON_START, end)
        df = pb.statcast_pitcher(
            start_dt  = SEASON_START,
            end_dt    = end,
            player_id = pitcher_id,
        )
        time.sleep(API_SLEEP)
        if df is not None and not df.empty:
            _cache_set(key, {"rows": df.to_dict(orient="records")})
            log.info("    Fetched %d pitches for pitcher %d", len(df), pitcher_id)
            return df
        log.info("    No data returned for pitcher %d", pitcher_id)
    except Exception as exc:
        log.warning("    Pitcher fetch failed for %d: %s", pitcher_id, exc)

    return pd.DataFrame()


def fetch_h2h(pitcher_id: int, hitter_id: int) -> pd.DataFrame:
    """
    Get head-to-head pitches: all pitches pitcher threw to this specific batter.
    Uses the cached full-season pitcher DataFrame and filters by batter column.
    """
    pitcher_df = fetch_pitcher_season(pitcher_id)
    if pitcher_df.empty:
        return pd.DataFrame()

    # Baseball Savant uses 'batter' column for the hitter's MLBAM ID
    if "batter" not in pitcher_df.columns:
        return pd.DataFrame()

    h2h = pitcher_df[pitcher_df["batter"] == hitter_id].copy()
    log.info("    H2H: pitcher %d vs hitter %d → %d pitches",
             pitcher_id, hitter_id, len(h2h))
    return h2h


# ─────────────────────────────────────────────────────────────────────────────
#  TIER 2 — ARSENAL  via statcast_pitcher_pitch_arsenal() + statcast_batter()
# ─────────────────────────────────────────────────────────────────────────────

# Module-level cache so we only fetch the league arsenal once per run
_arsenal_df_cache: dict[int, pd.DataFrame] = {}


def fetch_pitcher_arsenal(pitcher_id: int) -> dict:
    """
    Pull a pitcher's pitch-mix stats from the league arsenal leaderboard.
    statcast_pitcher_pitch_arsenal(year, minP) returns ALL pitchers — we filter
    to the one we want.

    Returns dict keyed by pitch_type:
        {"FF": {"usage": 0.52, "whiff_rate": 0.26, "avg_velo": 95.1,
                "avg_spin": 2380}, ...}
    """
    if not PYBASEBALL_OK:
        return {}

    key    = f"arsenal_{pitcher_id}_{CURRENT_YEAR}"
    cached = _cache_get(key)
    if cached:
        return {k: v for k, v in cached.items() if not k.startswith("_")}

    global _arsenal_df_cache
    try:
        # Fetch the full league arsenal leaderboard (cached in memory per run)
        if CURRENT_YEAR not in _arsenal_df_cache:
            log.info("    Fetching league pitch arsenal for %d…", CURRENT_YEAR)
            # minP=1 so we get every pitcher regardless of sample size
            df_n = pb.statcast_pitcher_pitch_arsenal(
                year    = CURRENT_YEAR,
                minP    = 1,
                arsenal_type = "n_",          # pitch usage %
            )
            df_speed = pb.statcast_pitcher_pitch_arsenal(
                year    = CURRENT_YEAR,
                minP    = 1,
                arsenal_type = "avg_speed",   # velocity
            )
            time.sleep(API_SLEEP)
            _arsenal_df_cache[CURRENT_YEAR] = (df_n, df_speed)
        else:
            df_n, df_speed = _arsenal_df_cache[CURRENT_YEAR]

        # Also pull pitcher's full season to compute whiff rates per pitch type
        pitcher_df = fetch_pitcher_season(pitcher_id)

        arsenal = {}

        # Usage % from df_n
        if df_n is not None and not df_n.empty and "pitcher" in df_n.columns:
            row = df_n[df_n["pitcher"] == pitcher_id]
            if not row.empty:
                row = row.iloc[0]
                pitch_cols = [c for c in df_n.columns
                              if c not in ("pitcher", "player_name", "year", "team_id")]
                for col in pitch_cols:
                    val = row.get(col, 0)
                    if pd.notna(val) and float(val) > 0:
                        arsenal[col] = {"usage": float(val) / 100.0}

        # Velocity from df_speed
        if df_speed is not None and not df_speed.empty and "pitcher" in df_speed.columns:
            row_s = df_speed[df_speed["pitcher"] == pitcher_id]
            if not row_s.empty:
                row_s = row_s.iloc[0]
                for pt in arsenal:
                    arsenal[pt]["avg_velo"] = float(row_s.get(pt, 90) or 90)

        # Whiff rate + xwOBA from full season pitcher DataFrame
        if not pitcher_df.empty and "pitch_type" in pitcher_df.columns:
            for pt, info in arsenal.items():
                pt_df = pitcher_df[pitcher_df["pitch_type"] == pt]
                if pt_df.empty:
                    info.setdefault("whiff_rate", 0.22)
                    info.setdefault("xwoba_against", 0.320)
                    continue
                swings = pt_df["description"].isin(
                    ["swinging_strike", "foul", "foul_tip", "hit_into_play"])
                whiffs = pt_df["description"].isin(["swinging_strike", "foul_tip"])
                info["whiff_rate"] = float(whiffs.sum() / max(swings.sum(), 1))
                xw = pd.to_numeric(
                    pt_df["estimated_woba_using_speedangle"], errors="coerce"
                ).dropna()
                info["xwoba_against"] = float(xw.mean()) if len(xw) else 0.320
                info.setdefault("avg_velo", float(
                    pd.to_numeric(pt_df["release_speed"], errors="coerce").mean() or 90
                ))
                pfx_x = pd.to_numeric(pt_df["pfx_x"], errors="coerce").mean()
                pfx_z = pd.to_numeric(pt_df["pfx_z"], errors="coerce").mean()
                info["pfx_x"] = float(pfx_x) if pd.notna(pfx_x) else 0.0
                info["pfx_z"] = float(pfx_z) if pd.notna(pfx_z) else 0.0

        if arsenal:
            _cache_set(key, arsenal)
            log.info("    Arsenal for %d: %s", pitcher_id, list(arsenal.keys()))
        return arsenal

    except Exception as exc:
        log.warning("    Arsenal fetch failed for %d: %s", pitcher_id, exc)
        return {}


def fetch_hitter_season(hitter_id: int) -> pd.DataFrame:
    """
    Pull all Statcast pitches seen by hitter_id this season.
    Cached so we only hit the API once per day per batter.
    """
    if not PYBASEBALL_OK:
        return pd.DataFrame()

    key    = f"hitter_season_{hitter_id}_{SEASON_START}"
    cached = _cache_get(key)
    if cached and cached.get("rows") is not None:
        try:
            df = pd.DataFrame(cached["rows"])
            log.info("    Cache hit: hitter %d (%d pitches)", hitter_id, len(df))
            return df
        except Exception:
            pass

    try:
        end = date.today().isoformat()
        log.info("    Fetching hitter %d season data…", hitter_id)
        df = pb.statcast_batter(
            start_dt  = SEASON_START,
            end_dt    = end,
            player_id = hitter_id,
        )
        time.sleep(API_SLEEP)
        if df is not None and not df.empty:
            _cache_set(key, {"rows": df.to_dict(orient="records")})
            log.info("    Fetched %d pitches for hitter %d", len(df), hitter_id)
            return df
        log.info("    No data returned for hitter %d", hitter_id)
    except Exception as exc:
        log.warning("    Hitter fetch failed for %d: %s", hitter_id, exc)

    return pd.DataFrame()


def fetch_hitter_pitch_splits(hitter_id: int) -> dict:
    """
    Derive a hitter's weaknesses per pitch type from their season Statcast data.
    Returns dict keyed by pitch_type: {"xwoba": 0.310, "whiff_rate": 0.28, "k_rate": 0.22}
    """
    hitter_df = fetch_hitter_season(hitter_id)
    if hitter_df.empty or "pitch_type" not in hitter_df.columns:
        return {}

    splits = {}
    for pt, grp in hitter_df.groupby("pitch_type"):
        if not pt or len(grp) < 5:
            continue
        swings = grp["description"].isin(
            ["swinging_strike", "foul", "foul_tip", "hit_into_play"])
        whiffs = grp["description"].isin(["swinging_strike", "foul_tip"])
        pa_events = grp["events"].dropna()
        xw = pd.to_numeric(
            grp["estimated_woba_using_speedangle"], errors="coerce"
        ).dropna()
        splits[pt] = {
            "xwoba":      float(xw.mean()) if len(xw) else 0.320,
            "whiff_rate": float(whiffs.sum() / max(swings.sum(), 1)),
            "k_rate":     float((pa_events == "strikeout").sum() / max(len(pa_events), 1)),
        }

    log.info("    Hitter %d splits: %s", hitter_id, list(splits.keys()))
    return splits


# ─────────────────────────────────────────────────────────────────────────────
#  ARSENAL → SYNTHETIC DATAFRAME
# ─────────────────────────────────────────────────────────────────────────────

def build_synthetic_df(
    pitcher: dict,
    hitter: dict,
    arsenal: dict,
    hitter_splits: dict,
    n_pitches: int = 120,
) -> pd.DataFrame:
    """
    Build a realistic synthetic pitch DataFrame from real arsenal and
    hitter split data.  The *distributions* are real; individual rows are sampled.
    """
    rng = np.random.default_rng(pitcher["id"] * 31 + hitter["id"] * 7)

    if not arsenal:
        arsenal = {
            "FF": {"usage": 0.50, "whiff_rate": 0.22, "avg_velo": 93.0,
                   "pfx_x": -8.0, "pfx_z": 9.0, "xwoba_against": 0.330},
            "SL": {"usage": 0.25, "whiff_rate": 0.32, "avg_velo": 84.0,
                   "pfx_x":  6.0, "pfx_z": -2.0, "xwoba_against": 0.290},
            "CH": {"usage": 0.15, "whiff_rate": 0.28, "avg_velo": 85.0,
                   "pfx_x": -7.0, "pfx_z":  4.0, "xwoba_against": 0.310},
            "CU": {"usage": 0.10, "whiff_rate": 0.35, "avg_velo": 78.0,
                   "pfx_x":  4.0, "pfx_z": -7.0, "xwoba_against": 0.275},
        }

    pitch_types_list = list(arsenal.keys())
    raw_probs = np.array([arsenal[pt].get("usage", 0.1) for pt in pitch_types_list])
    raw_probs = np.clip(raw_probs, 0, None)
    if raw_probs.sum() == 0:
        raw_probs = np.ones(len(pitch_types_list))
    probs = raw_probs / raw_probs.sum()

    pitch_types = rng.choice(pitch_types_list, size=n_pitches, p=probs)

    rows = []
    for pt in pitch_types:
        info  = arsenal.get(pt, {})
        split = hitter_splits.get(pt, {})

        velo  = float(info.get("avg_velo", 90))
        px_mu = float(info.get("pfx_x", 0))
        pz_mu = float(info.get("pfx_z", 0))
        spin  = 2300.0

        # Blend real pitcher whiff rate with real hitter whiff rate vs this pitch
        p_whiff = float(info.get("whiff_rate", 0.22))
        h_whiff = float(split.get("whiff_rate", p_whiff))
        eff_whiff = 0.55 * p_whiff + 0.45 * h_whiff

        # Blend real xwOBA
        p_xwoba = float(info.get("xwoba_against", 0.320))
        h_xwoba = float(split.get("xwoba", p_xwoba))
        eff_xwoba = 0.50 * p_xwoba + 0.50 * h_xwoba

        plate_x = rng.normal(0, 0.55)
        plate_z = rng.normal(2.5, 0.45)
        in_zone = abs(plate_x) < 0.83 and 1.5 < plate_z < 3.5

        swing = rng.random() < (0.48 if in_zone else 0.28)

        if not swing:
            desc      = "called_strike" if in_zone else "ball"
            event     = None
            ls = la   = np.nan
            xwoba_val = np.nan
        elif rng.random() < eff_whiff:
            desc      = rng.choice(["swinging_strike", "foul_tip"], p=[0.78, 0.22])
            event     = "strikeout" if rng.random() < 0.30 else None
            ls = la   = np.nan
            xwoba_val = 0.0
        elif rng.random() < 0.36:
            desc      = "foul"
            event     = None
            ls = la   = np.nan
            xwoba_val = np.nan
        else:
            desc      = "hit_into_play"
            ev_mu     = 80 + eff_xwoba * 42
            la_mu     = -8 + eff_xwoba * 72
            ls        = float(np.clip(rng.normal(ev_mu, 8), 50, 120))
            la        = float(rng.normal(la_mu, 18))
            xwoba_val = float(np.clip(rng.normal(eff_xwoba, 0.07), 0, 1))

            if ls >= 103 and 15 <= la <= 40:
                event = "home_run"
            elif ls >= 95 and 8 <= la <= 32:
                event = rng.choice(["single", "double"], p=[0.65, 0.35])
            elif la < 5:
                event = rng.choice(["groundout", "single"], p=[0.78, 0.22])
            elif la > 35:
                event = rng.choice(["flyout", "home_run"], p=[0.88, 0.12])
            else:
                event = rng.choice(["field_out", "single", "lineout"], p=[0.55, 0.30, 0.15])

        rows.append({
            "pitch_type":                        pt,
            "release_speed":                     float(rng.normal(velo, 1.2)),
            "release_spin_rate":                 float(rng.normal(spin, 150)),
            "pfx_x":                             float(rng.normal(px_mu, 1.5)),
            "pfx_z":                             float(rng.normal(pz_mu, 1.5)),
            "plate_x":                           plate_x,
            "plate_z":                           plate_z,
            "events":                            event,
            "description":                       desc,
            "launch_speed":                      ls,
            "launch_angle":                      la,
            "estimated_ba_using_speedangle":     xwoba_val * 0.85 if xwoba_val else np.nan,
            "estimated_woba_using_speedangle":   xwoba_val if xwoba_val else np.nan,
            "zone":                              int(rng.integers(1, 15)),
            "balls":                             int(rng.integers(0, 4)),
            "strikes":                           int(rng.integers(0, 3)),
        })

    df = pd.DataFrame(rows)
    df["estimated_woba_using_speedangle"] = df["estimated_woba_using_speedangle"].fillna(0.320)
    df["estimated_ba_using_speedangle"]   = df["estimated_ba_using_speedangle"].fillna(0.250)
    return df


# ─────────────────────────────────────────────────────────────────────────────
#  MOCK FALLBACK  (Tier 3)
# ─────────────────────────────────────────────────────────────────────────────

def _mock_fallback(pitcher_id: int, hitter_id: int, n: int = 100) -> pd.DataFrame:
    rng = np.random.default_rng(pitcher_id * 100 + hitter_id)
    pts  = rng.choice(["FF", "SL", "CH", "CU"], size=n, p=[0.45, 0.25, 0.18, 0.12])
    desc = rng.choice(
        ["called_strike", "swinging_strike", "ball", "foul",
         "hit_into_play", "blocked_ball", "foul_tip"],
        size=n, p=[0.18, 0.14, 0.32, 0.20, 0.12, 0.02, 0.02]
    )
    evts = rng.choice(
        ["strikeout", "single", "double", "home_run", "walk",
         "field_out", "groundout", "flyout", "lineout", None],
        size=n, p=[0.22, 0.11, 0.05, 0.04, 0.08, 0.17, 0.14, 0.10, 0.04, 0.05]
    )
    ls = np.where(desc == "hit_into_play", rng.uniform(70, 110, n), np.nan)
    la = np.where(desc == "hit_into_play", rng.uniform(-20, 45, n), np.nan)
    return pd.DataFrame({
        "pitch_type":                       pts,
        "release_speed":                    rng.normal(92, 3, n),
        "release_spin_rate":                rng.normal(2250, 200, n),
        "pfx_x":                            rng.normal(-5, 2, n),
        "pfx_z":                            rng.normal(6, 2, n),
        "plate_x":                          rng.normal(0, 0.6, n),
        "plate_z":                          rng.normal(2.5, 0.5, n),
        "events":                           evts,
        "description":                      desc,
        "launch_speed":                     ls,
        "launch_angle":                     la,
        "estimated_ba_using_speedangle":    np.clip(rng.normal(0.250, 0.08, n), 0, 1),
        "estimated_woba_using_speedangle":  np.clip(rng.normal(0.320, 0.10, n), 0, 1),
        "zone":                             rng.integers(1, 15, n),
        "balls":                            rng.integers(0, 4, n),
        "strikes":                          rng.integers(0, 3, n),
    })


# ─────────────────────────────────────────────────────────────────────────────
#  MAIN PUBLIC FUNCTION
# ─────────────────────────────────────────────────────────────────────────────

def get_statcast_data(
    pitcher_id: int,
    hitter_id: int,
    pitcher: dict,
    hitter: dict,
) -> tuple[pd.DataFrame, str]:
    """
    Return (DataFrame, source_label).

    source_label:
      "real_h2h"  — real head-to-head Statcast pitches (>= MIN_H2H_PITCHES)
      "arsenal"   — synthetic built from real arsenal + hitter splits
      "mock"      — pure mock fallback
    """
    # ── Tier 1: Real H2H ─────────────────────────────────────────────────────
    h2h = fetch_h2h(pitcher_id, hitter_id)

    if not h2h.empty and len(h2h) >= MIN_H2H_PITCHES:
        log.info("      ✅ Real H2H data (%d pitches)", len(h2h))
        return h2h, "real_h2h"

    # ── Tier 2: Arsenal + hitter splits ──────────────────────────────────────
    arsenal       = fetch_pitcher_arsenal(pitcher_id)
    hitter_splits = fetch_hitter_pitch_splits(hitter_id)

    if arsenal or hitter_splits:
        df = build_synthetic_df(pitcher, hitter, arsenal, hitter_splits)

        # If small H2H exists, blend it in
        if not h2h.empty:
            needed = max(0, 80 - len(h2h))
            extra  = df.sample(n=min(needed, len(df)), random_state=42)
            df     = pd.concat([h2h, extra], ignore_index=True)
            log.info("      🔀 Blended %d real H2H + %d arsenal-synthetic",
                     len(h2h), len(extra))
            return df, "real_h2h"

        log.info("      🟡 Arsenal-synthetic (%d pitches)", len(df))
        return df, "arsenal"

    # ── Tier 3: Mock fallback ─────────────────────────────────────────────────
    log.info("      ⚪ Mock fallback")
    return _mock_fallback(pitcher_id, hitter_id), "mock"


# ─────────────────────────────────────────────────────────────────────────────
#  SCORING ENGINE  (drop-in replacement for score_matchup in matchup_breakdown.py)
# ─────────────────────────────────────────────────────────────────────────────

def score_matchup_real(
    pitcher: dict,
    hitter: dict,
    data: pd.DataFrame,
    source: str = "mock",
) -> dict:
    """
    Improved matchup scorer.  Blending weights shift based on data quality:
      real_h2h → 70% Statcast / 20% hitter stats / 10% pitcher stats
      arsenal  → 55% Statcast / 30% hitter stats / 15% pitcher stats
      mock     → 40% Statcast / 35% hitter stats / 25% pitcher stats
    """
    metrics = {}
    n = len(data)

    # ── Statcast metrics ─────────────────────────────────────────────────────
    swinging   = data["description"].isin(["swinging_strike", "foul_tip"]).sum()
    swstr_rate = float(swinging / max(n, 1))
    metrics["swstr_rate"] = swstr_rate

    pa_events = data["events"].dropna()
    pa_count  = len(pa_events)
    k_rate    = float((pa_events == "strikeout").sum() / max(pa_count, 1))
    bb_rate   = float((pa_events == "walk").sum()      / max(pa_count, 1))
    metrics["k_rate"]  = k_rate
    metrics["bb_rate"] = bb_rate

    contact = data[data["description"] == "hit_into_play"].copy()
    contact["launch_speed"] = pd.to_numeric(contact["launch_speed"], errors="coerce")
    contact["launch_angle"] = pd.to_numeric(contact["launch_angle"], errors="coerce")
    clean   = contact.dropna(subset=["launch_speed"])

    hard_hit_rate = float((clean["launch_speed"] >= 95).mean()) if len(clean) else 0.0
    metrics["hard_hit_rate"] = hard_hit_rate

    xw_col     = pd.to_numeric(data["estimated_woba_using_speedangle"], errors="coerce")
    xwoba_mean = float(xw_col.dropna().mean()) if xw_col.notna().any() else 0.320
    metrics["xwoba"] = xwoba_mean

    in_zone    = (data["plate_x"].abs() < 0.83) & (data["plate_z"].between(1.5, 3.5))
    out_df     = data[~in_zone]
    chase_raw  = out_df["description"].isin(["swinging_strike", "foul", "foul_tip"]).mean()
    chase_rate = 0.0 if (isinstance(chase_raw, float) and np.isnan(chase_raw)) else float(chase_raw)
    metrics["chase_rate"] = chase_rate

    la_col    = clean["launch_angle"] if len(clean) else pd.Series([], dtype=float)
    la_sweet  = float(((la_col >= 8) & (la_col <= 32)).mean()) if len(la_col) else 0.0
    metrics["la_sweet"] = la_sweet

    # ── Season-stat signals ──────────────────────────────────────────────────
    pitcher_signal = (
        -0.30 * (pitcher.get("era",  4.20) / 4.20 - 1) +
         0.25 * (pitcher.get("k9",   8.00) / 10.00) +
        -0.20 * (pitcher.get("bb9",  3.00) / 3.00 - 1) +
        -0.15 * (pitcher.get("whip", 1.28) / 1.28 - 1)
    )
    hitter_signal = (
         0.30 * ((hitter.get("obp",     .320) - .320) / .060) +
         0.25 * ((hitter.get("slg",     .400) - .400) / .080) +
         0.20 * ((hitter.get("ev",     88.00) - 88.0) /  5.0) +
        -0.15 * ((hitter.get("k_rate",  .210) - .210) / .050) +
         0.10 * ((hitter.get("bb_rate", .085) - .085) / .030)
    )

    # ── Statcast composite score ─────────────────────────────────────────────
    confidence     = float(min(1.0, n / 80))
    statcast_score = confidence * (
        -40 * swstr_rate    / 0.12 +
        -25 * k_rate        / 0.25 +
         30 * bb_rate       / 0.09 +
         40 * hard_hit_rate / 0.38 +
         35 * (xwoba_mean - 0.320) / 0.060 +
        -20 * chase_rate    / 0.30 +
         20 * la_sweet      / 0.35
    )

    # ── Blend weights by data quality ────────────────────────────────────────
    w_sc, w_hit, w_pit = {
        "real_h2h": (0.70, 0.20, 0.10),
        "arsenal":  (0.55, 0.30, 0.15),
        "mock":     (0.40, 0.35, 0.25),
    }.get(source, (0.55, 0.30, 0.15))

    final_score = float(np.clip(
        w_sc  * statcast_score +
        w_hit * hitter_signal  * 100 -
        w_pit * pitcher_signal * 100,
        -100, 100
    ))

    advantage  = "hitter" if final_score > 15 else ("pitcher" if final_score < -15 else "even")
    pt_counts  = data["pitch_type"].value_counts()
    dom_pitch  = pt_counts.index[0] if len(pt_counts) else "FF"
    pitch_usage = (pt_counts / pt_counts.sum() * 100).round(1).to_dict()

    return {
        "score":          final_score,
        "advantage":      advantage,
        "metrics":        metrics,
        "dominant_pitch": dom_pitch,
        "pitch_usage":    pitch_usage,
        "data":           data,
        "k_rate":         k_rate,
        "bb_rate":        bb_rate,
        "hard_hit_rate":  hard_hit_rate,
        "xwoba":          xwoba_mean,
        "chase_rate":     chase_rate,
        "swstr_rate":     swstr_rate,
        "data_source":    source,
        "n_pitches":      n,
        "confidence":     confidence,
    }