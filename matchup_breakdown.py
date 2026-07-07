"""
⚾ MLB Matchup Breakdown Tool
================================
Pulls every pitcher/hitter matchup for a given game date,
scores each matchup using Statcast metrics, and generates
a full interactive HTML dashboard with heat maps, pitch diagrams,
and advantage ratings.

USAGE:
    python matchup_breakdown.py                     # today's games, auto-fetched
    python matchup_breakdown.py --date 2026-05-10   # specific date
    python matchup_breakdown.py --output my.html    # custom output file

HOW IT WORKS:
  1. lineup_fetcher.py queries the free MLB Stats API for today's schedule,
     probable starters, and confirmed lineups.
  2. statcast_engine.py fetches real Statcast data from Baseball Savant via
     pybaseball. Three tiers:
       - Tier 1: Real head-to-head pitch data (>= 25 pitches this season)
       - Tier 2: Real arsenal/pitch-mix + hitter weakness splits (synthetic)
       - Tier 3: Mock fallback (if pybaseball not installed)
  3. Results are cached in .statcast_cache/ for 1 day to keep runs fast.

DEPENDENCIES:
    pip install pandas numpy matplotlib seaborn scipy requests pybaseball
"""

import argparse
import json
import math
import random
import sys
import warnings
from datetime import datetime, timedelta
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.colors import LinearSegmentedColormap
import matplotlib.patheffects as pe
import numpy as np
import pandas as pd
import seaborn as sns
from io import BytesIO
import base64

warnings.filterwarnings("ignore")

# Windows consoles often default to a legacy codepage (e.g. cp1252) that can't
# encode the emoji used in this script's console output (⚾, ✅, ⚠️, →, …).
# Force UTF-8 on stdout/stderr so print() never crashes with UnicodeEncodeError,
# regardless of how the script is launched (terminal, double-clicked .bat, IDE, etc.).
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass

# ─────────────────────────────────────────────
#  CONFIGURATION
# ─────────────────────────────────────────────

PITCH_COLORS = {
    "FF": "#E63946",   # 4-Seam Fastball
    "SI": "#F4A261",   # Sinker
    "FC": "#E9C46A",   # Cutter
    "SL": "#2A9D8F",   # Slider
    "CU": "#264653",   # Curveball
    "CH": "#8338EC",   # Changeup
    "FS": "#06D6A0",   # Splitter
    "KC": "#118AB2",   # Knuckle Curve
    "KN": "#073B4C",   # Knuckleball
    "EP": "#FFB703",   # Eephus
}

PITCH_NAMES = {
    "FF": "4-Seam FB", "SI": "Sinker", "FC": "Cutter",
    "SL": "Slider", "CU": "Curveball", "CH": "Changeup",
    "FS": "Splitter", "KC": "Knuckle Curve", "KN": "Knuckleball",
    "EP": "Eephus",
}

ADVANTAGE_COLORS = {
    "hitter": "#00C9A7",
    "pitcher": "#FF6B6B",
    "even":    "#FFD93D",
}

TEAM_COLORS = {
    "NYY": ("#003087", "#C4CED4"), "BOS": ("#BD3039", "#0C2340"),
    "LAD": ("#005A9C", "#EF3E42"), "HOU": ("#002D62", "#EB6E1F"),
    "ATL": ("#CE1141", "#13274F"), "NYM": ("#002D72", "#FF5910"),
    "PHI": ("#E81828", "#002D72"), "CHC": ("#0E3386", "#CC3433"),
    "STL": ("#C41E3A", "#0C2340"), "SF":  ("#FD5A1E", "#27251F"),
    "SD":  ("#2F241D", "#FFC425"), "MIL": ("#12284B", "#FFC52F"),
    "MIN": ("#002B5C", "#D31145"), "CLE": ("#E31937", "#002B5C"),
    "DET": ("#0C2C56", "#FA4616"), "KC":  ("#004687", "#BD9B60"),
    "CWS": ("#27251F", "#C4CED4"), "TOR": ("#134A8E", "#E8291C"),
    "TB":  ("#092C5C", "#8FBCE6"), "BAL": ("#DF4601", "#27251F"),
    "SEA": ("#0C2C56", "#005C5C"), "OAK": ("#003831", "#EFB21E"),
    "LAA": ("#BA0021", "#003263"), "TEX": ("#003278", "#C0111F"),
    "COL": ("#33006F", "#C4CED4"), "ARI": ("#A71930", "#E3D4AD"),
    "MIA": ("#00A3E0", "#EF3340"), "WSH": ("#AB0003", "#14225A"),
    "PIT": ("#27251F", "#FDB827"), "CIN": ("#C6011F", "#000000"),
}

# ─────────────────────────────────────────────
#  MOCK DATA GENERATION  (replace with pybaseball)
# ─────────────────────────────────────────────

SAMPLE_PITCHERS = [
    {"name": "Gerrit Cole",      "team": "NYY", "id": 543037, "hand": "R", "era": 2.63, "k9": 12.1, "bb9": 1.8, "whip": 0.89},
    {"name": "Max Scherzer",     "team": "NYM", "id": 453286, "hand": "R", "era": 3.77, "k9": 10.8, "bb9": 2.4, "whip": 1.02},
    {"name": "Sandy Alcantara",  "team": "MIA", "id": 645261, "hand": "R", "era": 2.28, "k9": 9.2,  "bb9": 2.1, "whip": 0.98},
    {"name": "Spencer Strider",  "team": "ATL", "id": 675911, "hand": "R", "era": 3.86, "k9": 13.5, "bb9": 3.2, "whip": 1.12},
    {"name": "Corbin Burnes",    "team": "MIL", "id": 669203, "hand": "R", "era": 2.94, "k9": 10.6, "bb9": 1.9, "whip": 0.94},
    {"name": "Blake Snell",      "team": "SD",  "id": 605483, "hand": "L", "era": 3.38, "k9": 11.7, "bb9": 4.1, "whip": 1.11},
    {"name": "Justin Verlander", "team": "HOU", "id": 434378, "hand": "R", "era": 3.22, "k9": 9.1,  "bb9": 2.0, "whip": 0.99},
    {"name": "Clayton Kershaw",  "team": "LAD", "id": 477132, "hand": "L", "era": 2.46, "k9": 10.2, "bb9": 1.4, "whip": 0.91},
]

SAMPLE_HITTERS = [
    {"name": "Mookie Betts",      "team": "LAD", "id": 605141, "hand": "R", "avg": .307, "obp": .408, "slg": .569, "k_rate": 0.131, "bb_rate": 0.122, "ev": 90.2, "la": 16.1},
    {"name": "Ronald Acuña Jr.",  "team": "ATL", "id": 660670, "hand": "R", "avg": .337, "obp": .416, "slg": .596, "k_rate": 0.149, "bb_rate": 0.103, "ev": 91.4, "la": 14.8},
    {"name": "Freddie Freeman",   "team": "LAD", "id": 518692, "hand": "L", "avg": .331, "obp": .410, "slg": .567, "k_rate": 0.138, "bb_rate": 0.114, "ev": 90.8, "la": 18.2},
    {"name": "Juan Soto",         "team": "NYY", "id": 665742, "hand": "L", "avg": .288, "obp": .419, "slg": .519, "k_rate": 0.142, "bb_rate": 0.189, "ev": 91.2, "la": 17.4},
    {"name": "Paul Goldschmidt",  "team": "STL", "id": 502671, "hand": "R", "avg": .268, "obp": .349, "slg": .465, "k_rate": 0.211, "bb_rate": 0.111, "ev": 90.1, "la": 15.9},
    {"name": "Yordan Alvarez",    "team": "HOU", "id": 670541, "hand": "L", "avg": .306, "obp": .406, "slg": .583, "k_rate": 0.178, "bb_rate": 0.134, "ev": 94.3, "la": 19.6},
    {"name": "Francisco Lindor",  "team": "NYM", "id": 596019, "hand": "S", "avg": .261, "obp": .339, "slg": .449, "k_rate": 0.196, "bb_rate": 0.089, "ev": 88.7, "la": 12.3},
    {"name": "Nolan Arenado",     "team": "STL", "id": 571448, "hand": "R", "avg": .278, "obp": .345, "slg": .501, "k_rate": 0.168, "bb_rate": 0.089, "ev": 89.9, "la": 16.7},
    {"name": "Trea Turner",       "team": "PHI", "id": 607208, "hand": "R", "avg": .302, "obp": .362, "slg": .499, "k_rate": 0.181, "bb_rate": 0.079, "ev": 89.6, "la": 11.2},
    {"name": "José Ramírez",      "team": "CLE", "id": 608070, "hand": "S", "avg": .282, "obp": .355, "slg": .518, "k_rate": 0.124, "bb_rate": 0.098, "ev": 90.4, "la": 17.8},
    {"name": "Rafael Devers",     "team": "BOS", "id": 646240, "hand": "L", "avg": .279, "obp": .340, "slg": .521, "k_rate": 0.213, "bb_rate": 0.087, "ev": 91.7, "la": 20.1},
    {"name": "Pete Alonso",       "team": "NYM", "id": 624413, "hand": "R", "avg": .234, "obp": .333, "slg": .475, "k_rate": 0.244, "bb_rate": 0.122, "ev": 93.1, "la": 22.4},
]

GAMES_TEMPLATE = [
    {"home": "LAD", "away": "ATL", "time": "7:10 PM ET"},
    {"home": "NYY", "away": "NYM", "time": "7:05 PM ET"},
    {"home": "HOU", "away": "BOS", "time": "8:10 PM ET"},
    {"home": "STL", "away": "MIL", "time": "7:15 PM ET"},
    {"home": "CLE", "away": "PHI", "time": "6:10 PM ET"},
]


def generate_mock_statcast(pitcher_id: int, hitter_id: int, n_pitches: int = 80) -> pd.DataFrame:
    """
    Generate mock Statcast pitch-level data for a pitcher/hitter matchup.
    In production replace this with:
        from pybaseball import statcast_pitcher_vs_batter
        return statcast_pitcher_vs_batter(start_dt, end_dt, pitcher_id, hitter_id)
    """
    rng = np.random.default_rng(pitcher_id * 100 + hitter_id)

    pitch_mix_pool = [
        (["FF", "SL", "CH"], [0.50, 0.30, 0.20]),
        (["FF", "SI", "SL", "CU"], [0.40, 0.25, 0.20, 0.15]),
        (["FF", "FC", "SL", "CH"], [0.35, 0.25, 0.25, 0.15]),
        (["SI", "SL", "CU", "CH"], [0.38, 0.28, 0.18, 0.16]),
        (["FF", "CU", "CH"], [0.52, 0.28, 0.20]),
    ]
    pitch_types_list, probs = pitch_mix_pool[pitcher_id % len(pitch_mix_pool)]
    pitch_types = rng.choice(pitch_types_list, size=n_pitches, p=probs)

    velo_map = {"FF": (94, 2.5), "SI": (93, 2.0), "FC": (89, 1.5),
                "SL": (86, 2.0), "CU": (80, 2.0), "CH": (85, 2.0),
                "FS": (84, 1.5), "KC": (79, 2.0), "KN": (75, 4.0)}

    velocities, spins, pfx_x, pfx_z = [], [], [], []
    for pt in pitch_types:
        mu, sig = velo_map.get(pt, (88, 2))
        velocities.append(rng.normal(mu, sig))
        spins.append(rng.normal(2300, 200))
        pfx_x.append(rng.normal(-6 if pt in ["FF", "SI", "CH"] else 6, 2))
        pfx_z.append(rng.normal(8 if pt in ["FF", "FC"] else -4, 2))

    # Plate locations (strike zone approx x: -0.83 to 0.83, z: 1.5 to 3.5)
    px = rng.normal(0, 0.6, n_pitches)
    pz = rng.normal(2.5, 0.5, n_pitches)

    # Results
    event_pool   = ["strikeout", "single", "double", "home_run", "walk",
                    "field_out", "groundout", "flyout", "lineout", "hit_by_pitch"]
    event_probs  = [0.24, 0.12, 0.05, 0.04, 0.08, 0.18, 0.14, 0.10, 0.04, 0.01]
    events = rng.choice(event_pool, size=n_pitches, p=event_probs)

    desc_pool  = ["called_strike", "swinging_strike", "ball", "foul",
                  "hit_into_play", "blocked_ball", "foul_tip"]
    desc_probs = [0.18, 0.14, 0.32, 0.20, 0.12, 0.02, 0.02]
    descriptions = rng.choice(desc_pool, size=n_pitches, p=desc_probs)

    launch_speeds = np.where(events == "home_run",
                             rng.uniform(100, 115, n_pitches),
                             rng.uniform(65, 100, n_pitches))
    launch_angles = np.where(events == "home_run",
                             rng.uniform(25, 40, n_pitches),
                             rng.uniform(-20, 35, n_pitches))

    xba = np.clip(rng.normal(0.250, 0.100, n_pitches), 0, 1)
    xwoba = np.clip(rng.normal(0.320, 0.120, n_pitches), 0, 1)

    return pd.DataFrame({
        "pitch_type":       pitch_types,
        "release_speed":    velocities,
        "release_spin_rate": spins,
        "pfx_x":            pfx_x,
        "pfx_z":            pfx_z,
        "plate_x":          px,
        "plate_z":          pz,
        "events":           events,
        "description":      descriptions,
        "launch_speed":     launch_speeds,
        "launch_angle":     launch_angles,
        "estimated_ba_using_speedangle": xba,
        "estimated_woba_using_speedangle": xwoba,
        "zone":             rng.integers(1, 15, n_pitches),
        "balls":            rng.integers(0, 4, n_pitches),
        "strikes":          rng.integers(0, 3, n_pitches),
    })


def generate_mock_games(date_str: str) -> list[dict]:
    """
    Return mock game/lineup data for the given date.
    In production replace with:
        from pybaseball import schedule_and_record, get_lineups
    """
    rng = random.Random(hash(date_str))
    games = []
    for g in GAMES_TEMPLATE:
        pitchers_pool = SAMPLE_PITCHERS[:]
        hitters_pool  = SAMPLE_HITTERS[:]
        rng.shuffle(pitchers_pool)
        rng.shuffle(hitters_pool)

        home_pitcher = next(p for p in pitchers_pool if p["team"] == g["home"]) \
            if any(p["team"] == g["home"] for p in pitchers_pool) else pitchers_pool[0]
        away_pitcher = next(p for p in pitchers_pool if p["team"] == g["away"]) \
            if any(p["team"] == g["away"] for p in pitchers_pool) else pitchers_pool[1]

        home_lineup = [h for h in hitters_pool if h["team"] == g["home"]]
        away_lineup = [h for h in hitters_pool if h["team"] == g["away"]]

        # Fill with random players if lineup < 9
        extras = [h for h in hitters_pool if h["team"] not in [g["home"], g["away"]]]
        rng.shuffle(extras)
        while len(home_lineup) < 9: home_lineup.append(extras.pop(0) if extras else rng.choice(SAMPLE_HITTERS))
        while len(away_lineup) < 9: away_lineup.append(extras.pop(0) if extras else rng.choice(SAMPLE_HITTERS))

        games.append({
            "home_team":    g["home"],
            "away_team":    g["away"],
            "game_time":    g["time"],
            "home_pitcher": home_pitcher,
            "away_pitcher": away_pitcher,
            "home_lineup":  home_lineup[:9],
            "away_lineup":  away_lineup[:9],
            "venue":        f"{g['home']} Stadium",
        })
    return games


# ─────────────────────────────────────────────
#  MATCHUP SCORING ENGINE
# ─────────────────────────────────────────────

def score_matchup(pitcher: dict, hitter: dict, data: pd.DataFrame) -> dict:
    """
    Compute a comprehensive matchup score using Statcast-derived metrics.
    Returns score -100 (pure pitcher) to +100 (pure hitter), plus breakdown.
    """
    metrics = {}

    # 1. Strikeout rate (pitcher advantage)
    swinging = data["description"].isin(["swinging_strike", "foul_tip"]).sum()
    total_sw  = len(data)
    swstr_rate = swinging / max(total_sw, 1)
    metrics["swstr_rate"] = swstr_rate

    k_events = (data["events"] == "strikeout").sum()
    pa = data["events"].notna().sum()
    k_rate = k_events / max(pa, 1)
    metrics["k_rate"] = k_rate

    # 2. Walk rate (hitter advantage)
    bb_rate = (data["events"] == "walk").sum() / max(pa, 1)
    metrics["bb_rate"] = bb_rate

    # 3. Hard contact (hitter advantage)
    contact = data[data["description"] == "hit_into_play"]
    hard_hit_rate = (contact["launch_speed"] >= 95).mean() if len(contact) else 0
    metrics["hard_hit_rate"] = hard_hit_rate

    # 4. xwOBA (hitter advantage if high)
    xwoba_mean = data["estimated_woba_using_speedangle"].mean()
    metrics["xwoba"] = xwoba_mean

    # 5. Zone control (pitcher advantage if hitter chases)
    in_zone = ((data["plate_x"].abs() < 0.83) & (data["plate_z"].between(1.5, 3.5)))
    chase = data[~in_zone]["description"].isin(["swinging_strike", "foul", "foul_tip"]).mean()
    metrics["chase_rate"] = chase if not np.isnan(chase) else 0

    # 6. Launch angle sweet spot (hitter advantage)
    la_sweet = ((contact["launch_angle"] >= 8) & (contact["launch_angle"] <= 32)).mean() \
        if len(contact) else 0
    metrics["la_sweet"] = la_sweet

    # 7. Historical matchup-style weights using season stats
    # Pitcher quality signal
    pitcher_signal = (
        -0.30 * (pitcher.get("era", 4.0) / 4.0 - 1) +   # ERA (lower = better pitcher)
         0.25 * (pitcher.get("k9", 8.0) / 10.0) +         # K/9
        -0.20 * (pitcher.get("bb9", 3.0) / 3.0 - 1) +    # BB/9
        -0.15 * (pitcher.get("whip", 1.2) / 1.2 - 1)     # WHIP
    )
    # Hitter quality signal
    hitter_signal = (
         0.30 * ((hitter.get("obp", .330) - 0.330) / 0.060) +   # OBP
         0.25 * ((hitter.get("slg", .430) - 0.430) / 0.080) +   # SLG
         0.20 * ((hitter.get("ev",  88.0) - 88.0) / 5.0) +      # Exit Velo
        -0.15 * ((hitter.get("k_rate", 0.22) - 0.22) / 0.05) +  # K rate (lower = better)
         0.10 * ((hitter.get("bb_rate", 0.09) - 0.09) / 0.03)   # BB rate
    )

    # Statcast-derived score (positive = hitter favored)
    statcast_score = (
        -40 * swstr_rate / 0.12 +   # swinging strike hurts hitter
        -25 * k_rate / 0.25 +
         30 * bb_rate / 0.09 +
         40 * hard_hit_rate / 0.38 +
         35 * (xwoba_mean - 0.320) / 0.060 +
        -20 * chase / 0.30 +
         20 * la_sweet / 0.35
    )

    # Blend statcast + season stats
    final_score = np.clip(
        0.55 * statcast_score + 0.35 * hitter_signal * 100 - 0.10 * pitcher_signal * 100,
        -100, 100
    )

    if final_score > 15:
        advantage = "hitter"
    elif final_score < -15:
        advantage = "pitcher"
    else:
        advantage = "even"

    # Dominant pitch
    pitch_counts = data["pitch_type"].value_counts()
    dominant_pitch = pitch_counts.index[0] if len(pitch_counts) else "FF"

    # Pitch usage
    pitch_usage = (pitch_counts / pitch_counts.sum() * 100).round(1).to_dict()

    return {
        "score":          float(final_score),
        "advantage":      advantage,
        "metrics":        metrics,
        "dominant_pitch": dominant_pitch,
        "pitch_usage":    pitch_usage,
        "data":           data,
        "k_rate":         k_rate,
        "bb_rate":        bb_rate,
        "hard_hit_rate":  hard_hit_rate,
        "xwoba":          xwoba_mean,
        "chase_rate":     metrics["chase_rate"],
        "swstr_rate":     swstr_rate,
    }


# ─────────────────────────────────────────────
#  CHART GENERATORS  → base64 PNG
# ─────────────────────────────────────────────

def fig_to_b64(fig) -> str:
    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=130, bbox_inches="tight",
                facecolor=fig.get_facecolor(), edgecolor="none")
    buf.seek(0)
    b64 = base64.b64encode(buf.read()).decode()
    plt.close(fig)
    return b64


def make_zone_heatmap(data: pd.DataFrame, title: str = "") -> str:
    """Strike zone heat map showing contact / xwOBA by location."""
    fig, ax = plt.subplots(figsize=(4, 4.5))
    fig.patch.set_facecolor("#0D1117")
    ax.set_facecolor("#0D1117")

    # Grid xwOBA heatmap
    xi = np.linspace(-1.2, 1.2, 30)
    zi = np.linspace(1.0, 4.0, 30)
    XX, ZZ = np.meshgrid(xi, zi)
    WW = np.zeros_like(XX)

    for _, row in data.iterrows():
        dist = np.sqrt((XX - row["plate_x"])**2 + (ZZ - row["plate_z"])**2)
        w = np.exp(-dist**2 / (2 * 0.15**2))
        WW += w * row["estimated_woba_using_speedangle"]

    norm_ww = (WW - WW.min()) / (WW.max() - WW.min() + 1e-9)
    cmap = LinearSegmentedColormap.from_list("xwoba",
        ["#0D1117", "#003049", "#1A6B8A", "#F4A261", "#E63946"])
    ax.pcolormesh(XX, ZZ, norm_ww, cmap=cmap, shading="gouraud", alpha=0.9)

    # Strike zone box
    sz = mpatches.FancyBboxPatch((-0.83, 1.5), 1.66, 2.0,
        linewidth=1.5, edgecolor="#FFD93D", facecolor="none",
        boxstyle="square,pad=0")
    ax.add_patch(sz)

    # Inner grid lines
    for x in np.linspace(-0.83, 0.83, 4)[1:-1]:
        ax.axvline(x, color="#FFD93D", alpha=0.25, lw=0.6)
    for z in np.linspace(1.5, 3.5, 4)[1:-1]:
        ax.axhline(z, color="#FFD93D", alpha=0.25, lw=0.6)

    ax.set_xlim(-1.2, 1.2)
    ax.set_ylim(1.0, 4.0)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_title(title, color="#E0E6F0", fontsize=9, fontweight="bold", pad=6)

    for spine in ax.spines.values():
        spine.set_visible(False)

    return fig_to_b64(fig)


def make_pitch_movement(data: pd.DataFrame, pitcher_name: str) -> str:
    """Pitch movement scatter (pfx_x vs pfx_z) colored by pitch type."""
    fig, ax = plt.subplots(figsize=(4, 4))
    fig.patch.set_facecolor("#0D1117")
    ax.set_facecolor("#0D1117")

    for pt, grp in data.groupby("pitch_type"):
        color = PITCH_COLORS.get(pt, "#888888")
        ax.scatter(grp["pfx_x"], grp["pfx_z"],
                   c=color, alpha=0.65, s=22, edgecolors="none",
                   label=PITCH_NAMES.get(pt, pt), zorder=3)

    ax.axhline(0, color="#334155", lw=0.7)
    ax.axvline(0, color="#334155", lw=0.7)
    ax.set_xlabel("Horizontal Break (in)", color="#8899AA", fontsize=8)
    ax.set_ylabel("Vertical Break (in)", color="#8899AA", fontsize=8)
    ax.set_title(f"{pitcher_name}\nPitch Movement", color="#E0E6F0", fontsize=9, fontweight="bold")
    ax.tick_params(colors="#556677", labelsize=7)
    for spine in ax.spines.values():
        spine.set_color("#223344")

    leg = ax.legend(fontsize=7, loc="upper right",
                    facecolor="#111927", edgecolor="#223344",
                    labelcolor="#AABBCC", markerscale=1.2)
    return fig_to_b64(fig)


def make_pitch_donut(pitch_usage: dict, pitcher_name: str) -> str:
    """Pitch usage donut chart."""
    fig, ax = plt.subplots(figsize=(3.8, 3.8))
    fig.patch.set_facecolor("#0D1117")
    ax.set_facecolor("#0D1117")

    pts  = list(pitch_usage.keys())
    vals = [pitch_usage[p] for p in pts]
    colors = [PITCH_COLORS.get(p, "#667788") for p in pts]
    labels = [f"{PITCH_NAMES.get(p,p)}\n{v:.0f}%" for p, v in zip(pts, vals)]

    wedges, texts = ax.pie(vals, colors=colors, startangle=90,
                           wedgeprops=dict(width=0.55, edgecolor="#0D1117", linewidth=1.5),
                           labels=None)
    # Center text
    ax.text(0, 0, pitcher_name.split()[-1], ha="center", va="center",
            color="#E0E6F0", fontsize=11, fontweight="bold")

    # Legend
    leg_patches = [mpatches.Patch(color=c, label=l) for c, l in zip(colors, labels)]
    ax.legend(handles=leg_patches, fontsize=7, loc="lower center",
              bbox_to_anchor=(0.5, -0.12), ncol=2,
              facecolor="#111927", edgecolor="#223344", labelcolor="#AABBCC")
    ax.set_title("Pitch Mix", color="#E0E6F0", fontsize=9, fontweight="bold", pad=4)
    return fig_to_b64(fig)


def make_metrics_radar(matchup_result: dict, pitcher_name: str, hitter_name: str) -> str:
    """Radar chart of 6 key matchup metrics."""
    categories = ["SwStr%", "K Rate", "BB Rate", "Hard Hit%", "Chase%", "xwOBA"]
    N = len(categories)

    # Normalize to 0–1 (direction: higher = better for PITCHER for first 3, HITTER for rest)
    m = matchup_result["metrics"]
    vals = [
        np.clip(m["swstr_rate"] / 0.20, 0, 1),
        np.clip(matchup_result["k_rate"] / 0.35, 0, 1),
        np.clip(matchup_result["bb_rate"] / 0.15, 0, 1),
        np.clip(matchup_result["hard_hit_rate"] / 0.55, 0, 1),
        np.clip(m["chase_rate"] / 0.40, 0, 1),
        np.clip(matchup_result["xwoba"] / 0.500, 0, 1),
    ]

    angles = [n / N * 2 * math.pi for n in range(N)]
    vals_plot  = vals + [vals[0]]
    angles_plot = angles + [angles[0]]

    fig, ax = plt.subplots(figsize=(4, 4), subplot_kw=dict(polar=True))
    fig.patch.set_facecolor("#0D1117")
    ax.set_facecolor("#0D1117")

    ax.fill(angles_plot[:-1], vals_plot[:-1], alpha=0.25, color="#00C9A7")
    ax.plot(angles_plot, vals_plot, color="#00C9A7", lw=2)

    # Gridlines
    ax.set_rlabel_position(0)
    ax.set_yticks([0.25, 0.5, 0.75, 1.0])
    ax.set_yticklabels(["", "", "", ""], color="#556677")
    ax.yaxis.grid(color="#223344", lw=0.5)
    ax.xaxis.grid(color="#223344", lw=0.5)

    ax.set_xticks(angles)
    ax.set_xticklabels(categories, color="#8899AA", fontsize=8)
    ax.spines["polar"].set_color("#223344")
    ax.set_title("Matchup Metrics", color="#E0E6F0", fontsize=9, fontweight="bold", pad=14)
    return fig_to_b64(fig)


def make_spray_chart(data: pd.DataFrame, hitter_name: str) -> str:
    """Simple spray chart showing contact outcomes."""
    fig, ax = plt.subplots(figsize=(4, 3.8))
    fig.patch.set_facecolor("#0D1117")
    ax.set_facecolor("#0D1117")

    # Draw a simple field outline
    theta = np.linspace(np.pi * 0.12, np.pi * 0.88, 200)
    r_warn = 300
    ax.plot(r_warn * np.cos(theta), r_warn * np.sin(theta),
            color="#334455", lw=1.5, ls="--")
    ax.plot([0, -220], [0, 220], color="#334455", lw=1.0)
    ax.plot([0,  220], [0, 220], color="#334455", lw=1.0)
    ax.plot([-170, -220], [230, 220], color="#334455", lw=1.0)
    ax.plot([ 170,  220], [230, 220], color="#334455", lw=1.0)

    # Scatter contact by launch angle / direction (simulate)
    contact = data[data["description"] == "hit_into_play"].copy()
    rng2 = np.random.default_rng(42)
    directions = rng2.uniform(-45, 45, len(contact))  # degrees from center
    r_dist     = np.clip(contact["launch_speed"].values * 2.2, 0, 290)
    cx = r_dist * np.sin(np.radians(directions))
    cy = r_dist * np.cos(np.radians(directions))

    outcome_color = contact["events"].map({
        "home_run": "#E63946", "double": "#F4A261",
        "single": "#00C9A7",   "triple": "#FFD93D",
    }).fillna("#445566")

    ax.scatter(cx, cy, c=outcome_color, s=28, alpha=0.75, edgecolors="none", zorder=4)

    legend_items = [
        mpatches.Patch(color="#E63946", label="HR"),
        mpatches.Patch(color="#F4A261", label="2B"),
        mpatches.Patch(color="#00C9A7", label="1B"),
        mpatches.Patch(color="#445566", label="Out"),
    ]
    ax.legend(handles=legend_items, fontsize=7, loc="lower right",
              facecolor="#111927", edgecolor="#223344", labelcolor="#AABBCC")
    ax.set_xlim(-320, 320)
    ax.set_ylim(-40, 340)
    ax.set_xticks([]); ax.set_yticks([])
    ax.set_title(f"{hitter_name.split()[-1]}\nSpray Chart", color="#E0E6F0", fontsize=9, fontweight="bold")
    for spine in ax.spines.values():
        spine.set_visible(False)
    return fig_to_b64(fig)


# ─────────────────────────────────────────────
#  HTML BUILDER
# ─────────────────────────────────────────────

STYLE = """
:root {
    --bg:        #080C14;
    --surface:   #0D1117;
    --surface2:  #111927;
    --surface3:  #162035;
    --border:    #1E2D42;
    --text:      #D6E4F0;
    --muted:     #5A7A96;
    --accent:    #00C9A7;
    --red:       #FF6B6B;
    --gold:      #FFD93D;
    --hit:       #00C9A7;
    --pitch:     #FF6B6B;
    --even:      #FFD93D;
}

* { box-sizing: border-box; margin: 0; padding: 0; }

body {
    font-family: 'DM Sans', 'Segoe UI', sans-serif;
    background: var(--bg);
    color: var(--text);
    min-height: 100vh;
}

@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@300;400;500;700&family=Bebas+Neue&family=Space+Mono:wght@400;700&display=swap');

/* ── Header ─────────────────────────────── */
.site-header {
    background: linear-gradient(135deg, #0D1117 0%, #080C14 100%);
    border-bottom: 1px solid var(--border);
    padding: 20px 32px;
    display: flex;
    align-items: center;
    gap: 16px;
    position: sticky;
    top: 0;
    z-index: 100;
    backdrop-filter: blur(10px);
}
.header-logo {
    font-family: 'Bebas Neue', sans-serif;
    font-size: 2rem;
    letter-spacing: 3px;
    color: var(--accent);
    text-shadow: 0 0 30px rgba(0,201,167,0.3);
}
.header-sub {
    font-size: 0.75rem;
    color: var(--muted);
    letter-spacing: 2px;
    text-transform: uppercase;
    margin-top: 2px;
}
.header-date {
    margin-left: auto;
    font-family: 'Space Mono', monospace;
    font-size: 0.8rem;
    color: var(--muted);
    background: var(--surface2);
    border: 1px solid var(--border);
    padding: 6px 14px;
    border-radius: 6px;
}

/* ── Summary bar ─────────────────────────── */
.summary-bar {
    display: flex;
    gap: 12px;
    padding: 16px 32px;
    background: var(--surface);
    border-bottom: 1px solid var(--border);
}
.summary-pill {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 8px 18px;
    border-radius: 40px;
    font-size: 0.82rem;
    font-weight: 500;
    border: 1px solid;
}
.pill-hit   { background: rgba(0,201,167,.12); border-color: var(--hit);   color: var(--hit);   }
.pill-pitch { background: rgba(255,107,107,.12); border-color: var(--pitch); color: var(--pitch); }
.pill-even  { background: rgba(255,217,61,.12); border-color: var(--even);  color: var(--even);  }
.pill-dot { width: 8px; height: 8px; border-radius: 50%; background: currentColor; }
.pill-games { background: var(--surface2); border-color: var(--border); color: var(--muted); }

/* ── Main layout ─────────────────────────── */
.page-body { padding: 24px 32px; max-width: 1600px; margin: 0 auto; }
.game-section { margin-bottom: 40px; }

/* ── Game header ─────────────────────────── */
.game-header {
    display: flex;
    align-items: center;
    gap: 20px;
    padding: 18px 24px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 12px 12px 0 0;
    border-bottom: none;
}
.team-badge {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: 4px;
}
.team-abbr {
    font-family: 'Bebas Neue', sans-serif;
    font-size: 1.8rem;
    letter-spacing: 2px;
    line-height: 1;
}
.team-pitcher {
    font-size: 0.72rem;
    color: var(--muted);
    letter-spacing: 0.5px;
}
.vs-badge {
    font-family: 'Bebas Neue', sans-serif;
    font-size: 1.1rem;
    color: var(--muted);
    letter-spacing: 3px;
    padding: 0 12px;
}
.game-time {
    margin-left: auto;
    font-family: 'Space Mono', monospace;
    font-size: 0.75rem;
    color: var(--muted);
}
.game-venue { font-size: 0.75rem; color: var(--muted); margin-top: 2px; }
.lineup-badge {
    font-size: 0.62rem;
    font-weight: 700;
    letter-spacing: 0.8px;
    padding: 3px 8px;
    border-radius: 4px;
    text-transform: uppercase;
}
.badge-confirmed { background: rgba(0,201,167,.15); color: var(--hit);   border: 1px solid rgba(0,201,167,.3); }
.badge-projected { background: rgba(255,217,61,.10); color: var(--even);  border: 1px solid rgba(255,217,61,.3); }

/* ── Matchup grid ─────────────────────────── */
.matchup-grid {
    background: var(--surface2);
    border: 1px solid var(--border);
    border-radius: 0 0 12px 12px;
    overflow: hidden;
}
.matchup-row {
    display: grid;
    grid-template-columns: 28px 180px 180px 1fr 110px 80px;
    align-items: center;
    gap: 12px;
    padding: 10px 20px;
    border-bottom: 1px solid var(--border);
    transition: background 0.15s;
    cursor: pointer;
}
.matchup-row:last-child { border-bottom: none; }
.matchup-row:hover { background: var(--surface3); }
.matchup-header {
    font-size: 0.65rem;
    text-transform: uppercase;
    letter-spacing: 1.5px;
    color: var(--muted);
    font-weight: 500;
    cursor: default;
    padding: 10px 20px 8px;
}
.matchup-header:hover { background: transparent; }

.order-num {
    font-family: 'Space Mono', monospace;
    font-size: 0.7rem;
    color: var(--muted);
}
.player-cell { display: flex; flex-direction: column; gap: 2px; }
.player-name { font-size: 0.88rem; font-weight: 500; }
.player-meta { font-size: 0.68rem; color: var(--muted); }

/* ── Score bar ─────────────────────────────── */
.score-bar-wrap { display: flex; align-items: center; gap: 8px; }
.score-bar-bg {
    flex: 1;
    height: 6px;
    background: var(--surface3);
    border-radius: 3px;
    overflow: hidden;
    position: relative;
}
.score-bar-fill {
    height: 100%;
    border-radius: 3px;
    position: absolute;
    transition: width 0.6s ease;
}
.fill-hit   { background: linear-gradient(90deg, var(--hit),   #00e8c0); right: 0; }
.fill-pitch { background: linear-gradient(90deg, #ff4444, var(--pitch)); left: 0; }
.fill-even  { background: var(--even); left: 50%; transform: translateX(-50%); width: 20px !important; }

.score-val {
    font-family: 'Space Mono', monospace;
    font-size: 0.7rem;
    width: 40px;
    text-align: right;
}

/* ── Advantage badge ─────────────────────────── */
.adv-badge {
    font-size: 0.68rem;
    font-weight: 700;
    letter-spacing: 0.8px;
    text-transform: uppercase;
    padding: 3px 10px;
    border-radius: 4px;
    text-align: center;
}
.adv-hit   { background: rgba(0,201,167,.15); color: var(--hit);   border: 1px solid rgba(0,201,167,.3); }
.adv-pitch { background: rgba(255,107,107,.15); color: var(--pitch); border: 1px solid rgba(255,107,107,.3); }
.adv-even  { background: rgba(255,217,61,.12); color: var(--even);  border: 1px solid rgba(255,217,61,.3); }

/* ── Detail panel ─────────────────────────── */
.detail-panel {
    display: none;
    background: var(--bg);
    border: 1px solid var(--border);
    border-top: none;
    padding: 24px;
    gap: 20px;
}
.detail-panel.open { display: grid; grid-template-columns: repeat(auto-fill, minmax(240px, 1fr)); }
.chart-card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    overflow: hidden;
}
.chart-card img { width: 100%; display: block; }
.chart-title {
    font-size: 0.7rem;
    font-weight: 600;
    letter-spacing: 1px;
    text-transform: uppercase;
    color: var(--muted);
    padding: 10px 14px 6px;
}

/* ── Metric pills row ─────────────────────── */
.metric-pills {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    padding: 12px 20px;
    background: var(--surface);
    border-top: 1px solid var(--border);
}
.metric-pill {
    font-size: 0.7rem;
    color: var(--muted);
    background: var(--surface2);
    border: 1px solid var(--border);
    padding: 4px 10px;
    border-radius: 4px;
}
.metric-pill span { color: var(--text); font-weight: 600; }

/* ── Tab bar ─────────────────────────────── */
.tab-bar {
    display: flex;
    gap: 0;
    padding: 16px 32px 0;
    border-bottom: 1px solid var(--border);
    background: var(--surface);
    position: sticky;
    top: 72px;
    z-index: 90;
}
.tab-btn {
    font-family: 'DM Sans', sans-serif;
    font-size: 0.8rem;
    font-weight: 500;
    padding: 10px 20px;
    background: none;
    border: none;
    color: var(--muted);
    cursor: pointer;
    border-bottom: 2px solid transparent;
    margin-bottom: -1px;
    transition: color 0.2s, border-color 0.2s;
    letter-spacing: 0.5px;
    text-transform: uppercase;
}
.tab-btn.active { color: var(--accent); border-bottom-color: var(--accent); }
.tab-btn:hover  { color: var(--text); }
.game-panel { display: none; }
.game-panel.active { display: block; }

/* ── Scrollbar ─────────────────────────────── */
::-webkit-scrollbar { width: 6px; height: 6px; }
::-webkit-scrollbar-track { background: var(--surface); }
::-webkit-scrollbar-thumb { background: var(--border); border-radius: 3px; }
"""

SCRIPT = """
function toggleDetail(id) {
    const panel = document.getElementById('detail-' + id);
    if (!panel) return;
    const isOpen = panel.classList.contains('open');
    // close all
    document.querySelectorAll('.detail-panel').forEach(p => p.classList.remove('open'));
    if (!isOpen) panel.classList.add('open');
}

function switchTab(gameId) {
    document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
    document.querySelectorAll('.game-panel').forEach(p => p.classList.remove('active'));
    document.getElementById('tab-' + gameId).classList.add('active');
    document.getElementById('panel-' + gameId).classList.add('active');
}

document.addEventListener('DOMContentLoaded', () => {
    const firstTab = document.querySelector('.tab-btn');
    if (firstTab) firstTab.classList.add('active');
    const firstPanel = document.querySelector('.game-panel');
    if (firstPanel) firstPanel.classList.add('active');
});
"""


def advantage_class(advantage: str) -> str:
    return {"hitter": "adv-hit", "pitcher": "adv-pitch", "even": "adv-even"}[advantage]

def advantage_label(advantage: str) -> str:
    return {"hitter": "Hitter ▲", "pitcher": "Pitcher ▲", "even": "Even"}[advantage]

def score_bar_html(score: float) -> str:
    """Render a horizontal score bar."""
    abs_pct = min(abs(score) / 100 * 50, 50)
    if score > 15:
        return f"""
        <div class="score-bar-bg">
          <div class="score-bar-fill fill-hit" style="width:{abs_pct:.1f}%"></div>
        </div>
        <span class="score-val" style="color:var(--hit)">{score:+.0f}</span>"""
    elif score < -15:
        return f"""
        <div class="score-bar-bg">
          <div class="score-bar-fill fill-pitch" style="width:{abs_pct:.1f}%"></div>
        </div>
        <span class="score-val" style="color:var(--pitch)">{score:+.0f}</span>"""
    else:
        return f"""
        <div class="score-bar-bg">
          <div class="score-bar-fill fill-even"></div>
        </div>
        <span class="score-val" style="color:var(--even)">{score:+.0f}</span>"""


def hand_badge(hand: str) -> str:
    colors = {"R": "#E63946", "L": "#00C9A7", "S": "#FFD93D"}
    return f'<span style="font-size:0.6rem;background:{colors.get(hand,"#556")};color:#fff;padding:1px 5px;border-radius:3px;margin-left:4px;">{hand}</span>'


def build_game_html(game: dict, game_idx: int, date_str: str) -> tuple[str, dict]:
    """Build HTML for one game's matchup table + detail panels. Returns (html, stats)."""

    home_t = game["home_team"]
    away_t = game["away_team"]
    h_col  = TEAM_COLORS.get(home_t, ("#334", "#889"))[0]
    a_col  = TEAM_COLORS.get(away_t, ("#334", "#889"))[0]
    hp     = game["home_pitcher"]
    ap     = game["away_pitcher"]

    matchup_rows_html = ""
    detail_panels_html = ""
    stats = {"hitter": 0, "pitcher": 0, "even": 0, "total": 0}

    # For each away hitter vs home pitcher, then home hitter vs away pitcher
    matchup_pairs = (
        [(h, hp, "away", i+1) for i, h in enumerate(game["away_lineup"])] +
        [(h, ap, "home", i+1) for i, h in enumerate(game["home_lineup"])]
    )

    for pair_idx, (hitter, pitcher, side, order) in enumerate(matchup_pairs):
        uid = f"g{game_idx}_m{pair_idx}"

        # ── Real Statcast data (with arsenal/H2H fallback chain) ──────────
        try:
            from statcast_engine import get_statcast_data, score_matchup_real
            data, source = get_statcast_data(pitcher["id"], hitter["id"], pitcher, hitter)
            result = score_matchup_real(
                pitcher, hitter, data, source,
                home_team = game.get("home_team", ""),
            )
        except Exception:
            # If statcast_engine is unavailable, fall back gracefully
            data   = generate_mock_statcast(pitcher["id"], hitter["id"])
            result = score_matchup(pitcher, hitter, data)
            result["data_source"] = "mock"

        stats[result["advantage"]] += 1
        stats["total"] += 1

        # Charts
        zone_b64    = make_zone_heatmap(data,
                                        f"{hitter['name'].split()[-1]} vs {pitcher['name'].split()[-1]}")
        move_b64    = make_pitch_movement(data, pitcher["name"])
        donut_b64   = make_pitch_donut(result["pitch_usage"], pitcher["name"])
        radar_b64   = make_metrics_radar(result, pitcher["name"], hitter["name"])
        spray_b64   = make_spray_chart(data, hitter["name"])

        # Divider row between lineups
        divider = ""
        if pair_idx == len(game["away_lineup"]):
            divider = f"""
            <div class="matchup-row matchup-header" style="background:var(--surface3)">
              <div></div>
              <div style="color:var(--accent);letter-spacing:1px">{home_t} Lineup vs {ap['name']}</div>
              <div></div><div></div><div></div><div></div>
            </div>"""
        if pair_idx == 0:
            divider = f"""
            <div class="matchup-row matchup-header" style="background:var(--surface3)">
              <div></div>
              <div style="color:var(--accent);letter-spacing:1px">{away_t} Lineup vs {hp['name']}</div>
              <div></div><div></div><div></div><div></div>
            </div>"""

        # Score bar
        bar_html = score_bar_html(result["score"])

        t_col = a_col if side == "away" else h_col
        matchup_rows_html += f"""
        {divider}
        <div class="matchup-row" onclick="toggleDetail('{uid}')">
          <div class="order-num">{order}</div>
          <div class="player-cell">
            <div class="player-name" style="color:#E0E6F0">{hitter['name']}{hand_badge(hitter.get('hand','R'))}</div>
            <div class="player-meta">.{int(hitter.get('avg',.250)*1000):03d} / .{int(hitter.get('obp',.330)*1000):03d} / .{int(hitter.get('slg',.430)*1000):03d}</div>
          </div>
          <div class="player-cell">
            <div class="player-name" style="color:#E0E6F0">{pitcher['name']}{hand_badge(pitcher.get('hand','R'))}</div>
            <div class="player-meta">{pitcher.get('era',0.0):.2f} ERA · {pitcher.get('k9',0.0):.1f} K/9</div>
          </div>
          <div class="score-bar-wrap">{bar_html}</div>
          <div class="adv-badge {advantage_class(result['advantage'])}">{advantage_label(result['advantage'])}</div>
          <div style="font-size:0.7rem;color:var(--muted);text-align:right;font-family:'Space Mono',monospace">
            {result['dominant_pitch']} {result['pitch_usage'].get(result['dominant_pitch'],0.0):.0f}%
          </div>
        </div>"""

        # Metrics pills
        m = result["metrics"]
        src = result.get("data_source", "mock")
        src_label = {"real_h2h": "🟢 Real H2H", "arsenal": "🟡 Arsenal", "mock": "⚪ Mock"}[src]
        n_pitches  = result.get("n_pitches", 0)
        confidence = result.get("confidence", 0)
        # Platoon display
        platoon_type   = result.get("platoon_matchup", "unknown")
        platoon_sample = result.get("platoon_sample", 0)
        platoon_adj    = result.get("platoon_score", 0.0)
        platoon_emoji  = "🔴" if platoon_adj < -2 else ("🟢" if platoon_adj > 2 else "⚪")
        platoon_label  = "Same-hand" if platoon_type == "same_hand" else ("Opp-hand" if platoon_type == "opposite_hand" else "Unknown")
        platoon_tip    = f"{platoon_label} · adj {platoon_adj:+.1f} pts · {platoon_sample} pitches"
        # Park factor display
        park_factor  = result.get("park_factor", 1.0)
        park_score   = result.get("park_score", 0.0)
        park_emoji   = "🏔️" if park_factor >= 1.05 else ("🌊" if park_factor <= 0.97 else "⚾")
        park_label   = f"{park_factor*100:.0f}"
        pills = f"""
        <div class="metric-pills">
          <div class="metric-pill">SwStr%: <span>{m['swstr_rate']*100:.1f}%</span></div>
          <div class="metric-pill">K Rate: <span>{result['k_rate']*100:.1f}%</span></div>
          <div class="metric-pill">BB Rate: <span>{result['bb_rate']*100:.1f}%</span></div>
          <div class="metric-pill">Hard Hit%: <span>{result['hard_hit_rate']*100:.1f}%</span></div>
          <div class="metric-pill">Chase%: <span>{m['chase_rate']*100:.1f}%</span></div>
          <div class="metric-pill">xwOBA: <span>{result['xwoba']:.3f}</span></div>
          <div class="metric-pill">EV (avg): <span>{hitter.get('ev',88.0):.1f} mph</span></div>
          <div class="metric-pill">LA sweet-spot: <span>{m['la_sweet']*100:.1f}%</span></div>
          <div class="metric-pill" title="{platoon_tip}">{platoon_emoji} Platoon: <span>{platoon_label} ({platoon_adj:+.1f})</span></div>
          <div class="metric-pill" title="Park factor {park_label} · score adj {park_score:+.1f}">{park_emoji} Park: <span>{park_label} ({park_score:+.1f})</span></div>
          <div class="metric-pill" title="{n_pitches} pitches · {confidence*100:.0f}% confidence">Data: <span>{src_label}</span></div>
        </div>"""

        detail_panels_html += f"""
        <div id="detail-{uid}" class="detail-panel">
          <div class="chart-card">
            <div class="chart-title">Strike Zone xwOBA Heat Map</div>
            <img src="data:image/png;base64,{zone_b64}" alt="zone">
          </div>
          <div class="chart-card">
            <div class="chart-title">Pitch Movement Profile</div>
            <img src="data:image/png;base64,{move_b64}" alt="movement">
          </div>
          <div class="chart-card">
            <div class="chart-title">Pitch Mix</div>
            <img src="data:image/png;base64,{donut_b64}" alt="pitch mix">
          </div>
          <div class="chart-card">
            <div class="chart-title">Matchup Metrics Radar</div>
            <img src="data:image/png;base64,{radar_b64}" alt="radar">
          </div>
          <div class="chart-card">
            <div class="chart-title">Hitter Spray Chart</div>
            <img src="data:image/png;base64,{spray_b64}" alt="spray">
          </div>
        </div>
        {pills}"""

    # Header grid
    header_html = f"""
    <div class="matchup-row matchup-header">
      <div>#</div>
      <div>Hitter</div>
      <div>Pitcher</div>
      <div>Matchup Score</div>
      <div>Advantage</div>
      <div>Top Pitch</div>
    </div>"""

    game_html = f"""
    <div class="game-section">
      <div class="game-header">
        <div class="team-badge">
          <div class="team-abbr" style="color:{a_col}">{away_t}</div>
          <div class="team-pitcher">{ap['name']}</div>
        </div>
        <div class="vs-badge">@</div>
        <div class="team-badge">
          <div class="team-abbr" style="color:{h_col}">{home_t}</div>
          <div class="team-pitcher">{hp['name']}</div>
        </div>
        <div style="margin-left:auto;text-align:right">
          <div class="game-time">{game['game_time']}</div>
          <div class="game-venue">{game['venue']}</div>
          <div style="margin-top:6px;display:flex;gap:6px;justify-content:flex-end">
            <span class="lineup-badge {'badge-confirmed' if game.get('home_lineup_confirmed') else 'badge-projected'}">
              {home_t} {'✓ CONFIRMED' if game.get('home_lineup_confirmed') else '⚡ PROJECTED'}
            </span>
            <span class="lineup-badge {'badge-confirmed' if game.get('away_lineup_confirmed') else 'badge-projected'}">
              {away_t} {'✓ CONFIRMED' if game.get('away_lineup_confirmed') else '⚡ PROJECTED'}
            </span>
          </div>
        </div>
      </div>
      <div class="matchup-grid">
        {header_html}
        {matchup_rows_html}
        {detail_panels_html}
      </div>
    </div>"""

    return game_html, stats


def build_html(date_str: str, games: list[dict], output_path: str):
    print(f"⚾  Building matchup breakdown for {date_str}  ({len(games)} games)…")

    tab_buttons = ""
    tab_panels  = ""
    total_stats = {"hitter": 0, "pitcher": 0, "even": 0, "total": 0}

    for i, game in enumerate(games):
        print(f"  → Processing {game['away_team']} @ {game['home_team']} …")
        game_html, stats = build_game_html(game, i, date_str)
        for k in stats:
            total_stats[k] += stats[k]
        gid = f"game{i}"
        label = f"{game['away_team']} @ {game['home_team']}"
        tab_buttons += f'<button class="tab-btn" id="tab-{gid}" onclick="switchTab(\'{gid}\')">{label}</button>'
        tab_panels  += f'<div class="game-panel" id="panel-{gid}">{game_html}</div>'

    n_h = total_stats["hitter"]
    n_p = total_stats["pitcher"]
    n_e = total_stats["even"]
    n_t = total_stats["total"]
    n_g = len(games)

    summary_html = f"""
    <div class="summary-bar">
      <div class="summary-pill pill-games"><div class="pill-dot"></div>{n_g} Games · {n_t} Matchups</div>
      <div class="summary-pill pill-hit"><div class="pill-dot"></div>Hitter Favored: {n_h} ({n_h/max(n_t,1)*100:.0f}%)</div>
      <div class="summary-pill pill-pitch"><div class="pill-dot"></div>Pitcher Favored: {n_p} ({n_p/max(n_t,1)*100:.0f}%)</div>
      <div class="summary-pill pill-even"><div class="pill-dot"></div>Even: {n_e} ({n_e/max(n_t,1)*100:.0f}%)</div>
    </div>"""

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>MLB Matchup Breakdown · {date_str}</title>
  <link rel="preconnect" href="https://fonts.googleapis.com">
  <style>{STYLE}</style>
</head>
<body>
  <header class="site-header">
    <div>
      <div class="header-logo">⚾ MATCHUP BREAKDOWN</div>
      <div class="header-sub">Statcast Pitcher / Hitter Analysis</div>
    </div>
    <div class="header-date">{date_str}</div>
  </header>
  {summary_html}
  <div class="tab-bar">{tab_buttons}</div>
  <div class="page-body">{tab_panels}</div>
  <script>{SCRIPT}</script>
</body>
</html>"""

    Path(output_path).write_text(html, encoding="utf-8")
    print(f"\n✅  Dashboard saved → {output_path}")


# ─────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="MLB Matchup Breakdown Tool")
    parser.add_argument("--date",   default=None,
                        help="Game date YYYY-MM-DD (default: today)")
    parser.add_argument("--output", default=None,
                        help="Output HTML file (default: matchups_YYYY-MM-DD.html)")
    parser.add_argument("--mock",   action="store_true",
                        help="Use built-in mock games instead of live API fetch")
    parser.add_argument("--mock-games", type=int, default=5,
                        help="Number of mock games (only with --mock)")
    args = parser.parse_args()

    target_date = args.date or datetime.today().strftime("%Y-%m-%d")
    output_file = args.output or f"matchups_{target_date}.html"

    if args.mock:
        print("⚾  Running in MOCK mode (no live data fetch)")
        games = generate_mock_games(target_date)[:args.mock_games]
    else:
        # ── Auto-fetch from MLB Stats API ──────────────────────────────────
        try:
            from lineup_fetcher import fetch_games
            games = fetch_games(target_date)
        except ImportError:
            print("⚠️  lineup_fetcher.py not found — falling back to mock data.")
            print("    Make sure lineup_fetcher.py is in the same directory.\n")
            games = generate_mock_games(target_date)[:5]
        except Exception as exc:
            print(f"⚠️  Live fetch failed ({exc}) — falling back to mock data.\n")
            games = generate_mock_games(target_date)[:5]

        if not games:
            print(f"No games found for {target_date}. "
                  "Try --mock to see sample output.")
            return

    build_html(target_date, games, output_file)


if __name__ == "__main__":
    main()
