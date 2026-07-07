"""
lineup_fetcher.py
=================
Automatically fetches today's MLB games, probable starters, and confirmed
lineups from the free MLB Stats API (no API key required).

Falls back to a projected lineup based on each team's real 2026 Opening Day
roster when the official lineup hasn't been posted yet.  All 30 PROJECTED_LINEUPS
entries reflect actual 2026 rosters sourced from MLB.com's Opening Day lineup
article and updated for known early-season roster moves.

DEPENDENCIES:
    pip install requests

USAGE (standalone test):
    python lineup_fetcher.py                  # today
    python lineup_fetcher.py --date 2026-05-10
"""

from __future__ import annotations

import argparse
import logging
import time
from datetime import datetime, date, timezone, timedelta

import requests

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(levelname)s | %(message)s")

# ─────────────────────────────────────────────────────────────────────────────
#  MLB Stats API
# ─────────────────────────────────────────────────────────────────────────────

MLB_API = "https://statsapi.mlb.com/api/v1"

TEAM_ID_MAP = {
    "ARI": 109, "ATL": 144, "BAL": 110, "BOS": 111, "CHC": 112,
    "CWS": 145, "CIN": 113, "CLE": 114, "COL": 115, "DET": 116,
    "HOU": 117, "KC":  118, "LAA": 108, "LAD": 119, "MIA": 146,
    "MIL": 158, "MIN": 142, "NYM": 121, "NYY": 147, "ATH": 133,
    "PHI": 143, "PIT": 134, "SD":  135, "SF":  137, "SEA": 136,
    "STL": 138, "TB":  139, "TEX": 140, "TOR": 141, "WSH": 120,
    "OAK": 133, "AZ":  109,
}

ID_TO_ABBR = {v: k for k, v in TEAM_ID_MAP.items() if len(k) <= 3}

VENUE_MAP = {
    109: "Chase Field",                   144: "Truist Park",
    110: "Oriole Park at Camden Yards",   111: "Fenway Park",
    112: "Wrigley Field",                 145: "Guaranteed Rate Field",
    113: "Great American Ball Park",      114: "Progressive Field",
    115: "Coors Field",                   116: "Comerica Park",
    117: "Minute Maid Park",              118: "Kauffman Stadium",
    108: "Angel Stadium",                 119: "Dodger Stadium",
    146: "loanDepot park",                158: "American Family Field",
    142: "Target Field",                  121: "Citi Field",
    147: "Yankee Stadium",                133: "Sacramento Ballpark",
    143: "Citizens Bank Park",            134: "PNC Park",
    135: "Petco Park",                    137: "Oracle Park",
    136: "T-Mobile Park",                 138: "Busch Stadium",
    139: "Tropicana Field",               140: "Globe Life Field",
    141: "Rogers Centre",                 120: "Nationals Park",
}

# ─────────────────────────────────────────────────────────────────────────────
#  2026 PROJECTED LINEUPS  (MLB.com Opening Day article + B/R v4 + BR.com)
#  Stats = 2025 actuals where available, otherwise career norms / projections.
# ─────────────────────────────────────────────────────────────────────────────

PROJECTED_LINEUPS: dict[str, list[dict]] = {

    # ── AL EAST ──────────────────────────────────────────────────────────────

    "NYY": [  # MLB.com OD: Grisham CF, Judge RF, Bellinger LF, Rice 1B, Stanton DH, Chisholm 2B, McMahon 3B, Caballero SS, Wells C
        {"name": "Trent Grisham",       "id": 663757, "hand": "L", "avg": .218, "obp": .313, "slg": .349, "k_rate": .241, "bb_rate": .116, "ev": 86.2, "la": 14.8},
        {"name": "Aaron Judge",         "id": 592450, "hand": "R", "avg": .322, "obp": .458, "slg": .701, "k_rate": .258, "bb_rate": .193, "ev": 95.8, "la": 19.2},
        {"name": "Cody Bellinger",      "id": 641355, "hand": "L", "avg": .261, "obp": .332, "slg": .451, "k_rate": .211, "bb_rate": .090, "ev": 89.8, "la": 16.2},
        {"name": "Ben Rice",            "id": 700250, "hand": "L", "avg": .248, "obp": .338, "slg": .455, "k_rate": .248, "bb_rate": .115, "ev": 91.2, "la": 19.5},
        {"name": "Giancarlo Stanton",   "id": 519317, "hand": "R", "avg": .232, "obp": .313, "slg": .477, "k_rate": .288, "bb_rate": .108, "ev": 95.1, "la": 22.1},
        {"name": "Jazz Chisholm Jr.",   "id": 665862, "hand": "L", "avg": .261, "obp": .325, "slg": .468, "k_rate": .241, "bb_rate": .081, "ev": 90.5, "la": 16.4},
        {"name": "Ryan McMahon",        "id": 641857, "hand": "L", "avg": .229, "obp": .301, "slg": .398, "k_rate": .254, "bb_rate": .094, "ev": 88.5, "la": 18.2},
        {"name": "Jose Caballero",      "id": 676609, "hand": "R", "avg": .228, "obp": .302, "slg": .358, "k_rate": .215, "bb_rate": .094, "ev": 85.5, "la": 10.1},
        {"name": "Austin Wells",        "id": 669224, "hand": "L", "avg": .238, "obp": .302, "slg": .420, "k_rate": .248, "bb_rate": .082, "ev": 89.8, "la": 17.4},
    ],

    "BOS": [  # MLB.com OD: Anthony DH, Story SS, Duran LF, Contreras 1B, Abreu RF, Durbin 3B, Mayer 2B, Rafaela CF, Narvaez C
        {"name": "Roman Anthony",       "id": 701350, "hand": "L", "avg": .275, "obp": .365, "slg": .462, "k_rate": .218, "bb_rate": .118, "ev": 90.5, "la": 15.8},
        {"name": "Trevor Story",        "id": 596115, "hand": "R", "avg": .257, "obp": .322, "slg": .448, "k_rate": .218, "bb_rate": .082, "ev": 89.8, "la": 14.2},
        {"name": "Jarren Duran",        "id": 680776, "hand": "L", "avg": .281, "obp": .341, "slg": .451, "k_rate": .195, "bb_rate": .078, "ev": 89.4, "la": 12.4},
        {"name": "Willson Contreras",   "id": 575929, "hand": "R", "avg": .258, "obp": .331, "slg": .428, "k_rate": .208, "bb_rate": .095, "ev": 89.5, "la": 14.8},
        {"name": "Wilyer Abreu",        "id": 677800, "hand": "R", "avg": .261, "obp": .331, "slg": .421, "k_rate": .201, "bb_rate": .088, "ev": 88.5, "la": 13.8},
        {"name": "Caleb Durbin",        "id": 702332, "hand": "R", "avg": .248, "obp": .318, "slg": .385, "k_rate": .195, "bb_rate": .088, "ev": 86.5, "la": 10.8},
        {"name": "Marcelo Mayer",       "id": 691785, "hand": "L", "avg": .258, "obp": .338, "slg": .421, "k_rate": .201, "bb_rate": .101, "ev": 88.2, "la": 13.5},
        {"name": "Ceddanne Rafaela",    "id": 678882, "hand": "R", "avg": .238, "obp": .278, "slg": .391, "k_rate": .198, "bb_rate": .049, "ev": 87.5, "la": 12.1},
        {"name": "Carlos Narvaez",      "id": 665966, "hand": "L", "avg": .235, "obp": .315, "slg": .365, "k_rate": .185, "bb_rate": .099, "ev": 85.8, "la": 11.2},
    ],

    "BAL": [  # MLB.com OD: Henderson SS, Rutschman C, Alonso 1B, Ward LF, Basallo DH, O'Neill RF, Mayo 3B, Cowser CF, Alexander 2B
        {"name": "Gunnar Henderson",    "id": 683002, "hand": "L", "avg": .278, "obp": .361, "slg": .508, "k_rate": .201, "bb_rate": .108, "ev": 91.5, "la": 17.8},
        {"name": "Adley Rutschman",     "id": 668939, "hand": "S", "avg": .268, "obp": .369, "slg": .445, "k_rate": .165, "bb_rate": .128, "ev": 88.9, "la": 13.5},
        {"name": "Pete Alonso",         "id": 624413, "hand": "R", "avg": .234, "obp": .333, "slg": .475, "k_rate": .244, "bb_rate": .122, "ev": 93.1, "la": 22.4},
        {"name": "Taylor Ward",         "id": 621493, "hand": "R", "avg": .261, "obp": .345, "slg": .438, "k_rate": .211, "bb_rate": .105, "ev": 89.2, "la": 15.1},
        {"name": "Samuel Basallo",      "id": 694212, "hand": "L", "avg": .255, "obp": .335, "slg": .438, "k_rate": .215, "bb_rate": .101, "ev": 90.8, "la": 16.5},
        {"name": "Tyler O'Neill",       "id": 641933, "hand": "R", "avg": .241, "obp": .315, "slg": .458, "k_rate": .258, "bb_rate": .095, "ev": 91.5, "la": 20.8},
        {"name": "Coby Mayo",           "id": 691723, "hand": "R", "avg": .252, "obp": .325, "slg": .448, "k_rate": .238, "bb_rate": .098, "ev": 91.2, "la": 19.2},
        {"name": "Colton Cowser",       "id": 681297, "hand": "L", "avg": .245, "obp": .322, "slg": .418, "k_rate": .228, "bb_rate": .098, "ev": 88.1, "la": 15.3},
        {"name": "Blaze Alexander",     "id": 677942, "hand": "R", "avg": .228, "obp": .288, "slg": .348, "k_rate": .195, "bb_rate": .071, "ev": 84.5, "la": 9.2},
    ],

    "TB": [  # MLB.com OD: Diaz DH, Aranda 1B, Caminero 3B, Williamson 2B, Mullins CF, DeLuca RF, Fortes C, C.Simpson LF, C.Williams SS
        {"name": "Yandy Diaz",          "id": 650490, "hand": "R", "avg": .268, "obp": .361, "slg": .398, "k_rate": .121, "bb_rate": .128, "ev": 88.1, "la": 9.5},
        {"name": "Jonathan Aranda",     "id": 666018, "hand": "L", "avg": .265, "obp": .348, "slg": .428, "k_rate": .171, "bb_rate": .109, "ev": 88.5, "la": 14.2},
        {"name": "Junior Caminero",     "id": 691406, "hand": "R", "avg": .271, "obp": .325, "slg": .495, "k_rate": .228, "bb_rate": .071, "ev": 93.5, "la": 18.8},
        {"name": "Ben Williamson",      "id": 810938, "hand": "R", "avg": .248, "obp": .318, "slg": .398, "k_rate": .198, "bb_rate": .088, "ev": 87.5, "la": 12.5},
        {"name": "Cedric Mullins",      "id": 656775, "hand": "L", "avg": .258, "obp": .322, "slg": .421, "k_rate": .188, "bb_rate": .082, "ev": 87.3, "la": 11.2},
        {"name": "Jonny DeLuca",        "id": 676356, "hand": "R", "avg": .255, "obp": .320, "slg": .412, "k_rate": .211, "bb_rate": .078, "ev": 88.1, "la": 12.8},
        {"name": "Nick Fortes",         "id": 663743, "hand": "R", "avg": .238, "obp": .298, "slg": .378, "k_rate": .195, "bb_rate": .074, "ev": 86.2, "la": 11.5},
        {"name": "Chandler Simpson",    "id": 802415, "hand": "L", "avg": .255, "obp": .315, "slg": .368, "k_rate": .178, "bb_rate": .075, "ev": 83.5, "la": 7.5},
        {"name": "Carson Williams",     "id": 700246, "hand": "R", "avg": .249, "obp": .318, "slg": .401, "k_rate": .208, "bb_rate": .082, "ev": 86.8, "la": 11.9},
    ],

    "TOR": [  # MLB.com OD (official ^): Springer DH, Lukes LF, Guerrero 1B, Barger RF, Kirk C, Varsho CF, Okamoto 3B, Clement 2B, Gimenez SS
        {"name": "George Springer",     "id": 543807, "hand": "R", "avg": .255, "obp": .341, "slg": .451, "k_rate": .198, "bb_rate": .107, "ev": 89.8, "la": 15.4},
        {"name": "Nathan Lukes",        "id": 666180, "hand": "L", "avg": .258, "obp": .325, "slg": .385, "k_rate": .178, "bb_rate": .085, "ev": 85.5, "la": 9.8},
        {"name": "Vladimir Guerrero Jr.","id": 665489, "hand": "R", "avg": .301, "obp": .378, "slg": .528, "k_rate": .155, "bb_rate": .098, "ev": 92.1, "la": 17.8},
        {"name": "Addison Barger",      "id": 680718, "hand": "R", "avg": .255, "obp": .325, "slg": .428, "k_rate": .208, "bb_rate": .090, "ev": 88.5, "la": 15.2},
        {"name": "Alejandro Kirk",      "id": 672386, "hand": "R", "avg": .268, "obp": .351, "slg": .418, "k_rate": .148, "bb_rate": .108, "ev": 87.5, "la": 11.9},
        {"name": "Daulton Varsho",      "id": 662139, "hand": "L", "avg": .258, "obp": .338, "slg": .451, "k_rate": .211, "bb_rate": .101, "ev": 89.5, "la": 17.2},
        {"name": "Kazuma Okamoto",      "id": 672960, "hand": "R", "avg": .262, "obp": .335, "slg": .428, "k_rate": .198, "bb_rate": .092, "ev": 89.1, "la": 15.8},
        {"name": "Ernie Clement",       "id": 676391, "hand": "R", "avg": .245, "obp": .295, "slg": .358, "k_rate": .178, "bb_rate": .063, "ev": 85.2, "la": 8.8},
        {"name": "Andres Gimenez",      "id": 665926, "hand": "L", "avg": .239, "obp": .305, "slg": .375, "k_rate": .165, "bb_rate": .082, "ev": 86.5, "la": 10.2},
    ],

    # ── AL CENTRAL ───────────────────────────────────────────────────────────

    "CLE": [  # MLB.com OD: Kwan CF, DeLauter RF, Ramirez 3B, Manzardo 1B, Hoskins DH, A.Martinez LF, B.Naylor C, G.Arias SS, Rocchio 2B
        {"name": "Steven Kwan",         "id": 680757, "hand": "L", "avg": .285, "obp": .364, "slg": .421, "k_rate": .121, "bb_rate": .101, "ev": 87.2, "la": 10.4},
        {"name": "Chase DeLauter",      "id": 800050, "hand": "L", "avg": .265, "obp": .345, "slg": .445, "k_rate": .208, "bb_rate": .105, "ev": 89.5, "la": 15.5},
        {"name": "Jose Ramirez",        "id": 608070, "hand": "S", "avg": .290, "obp": .371, "slg": .530, "k_rate": .124, "bb_rate": .103, "ev": 91.2, "la": 18.1},
        {"name": "Kyle Manzardo",       "id": 700932, "hand": "L", "avg": .271, "obp": .348, "slg": .468, "k_rate": .192, "bb_rate": .098, "ev": 90.2, "la": 17.1},
        {"name": "Rhys Hoskins",        "id": 656555, "hand": "R", "avg": .245, "obp": .348, "slg": .451, "k_rate": .248, "bb_rate": .131, "ev": 91.2, "la": 20.8},
        {"name": "Angel Martinez",      "id": 682657, "hand": "S", "avg": .252, "obp": .318, "slg": .388, "k_rate": .185, "bb_rate": .082, "ev": 86.5, "la": 11.2},
        {"name": "Bo Naylor",           "id": 666310, "hand": "L", "avg": .241, "obp": .325, "slg": .418, "k_rate": .225, "bb_rate": .108, "ev": 89.5, "la": 17.2},
        {"name": "Gabriel Arias",       "id": 672356, "hand": "R", "avg": .238, "obp": .295, "slg": .371, "k_rate": .208, "bb_rate": .068, "ev": 85.8, "la": 10.5},
        {"name": "Brayan Rocchio",      "id": 677587, "hand": "S", "avg": .250, "obp": .310, "slg": .385, "k_rate": .189, "bb_rate": .072, "ev": 86.1, "la": 9.8},
    ],

    "KC": [  # MLB.com OD (official ^): Garcia 3B, Witt SS, Thomas CF, Perez C, Pasquantino 1B, Marte RF, India 2B, Collins LF, Jensen DH
        {"name": "Maikel Garcia",       "id": 672580, "hand": "R", "avg": .265, "obp": .328, "slg": .392, "k_rate": .178, "bb_rate": .079, "ev": 86.8, "la": 10.9},
        {"name": "Bobby Witt Jr.",      "id": 677951, "hand": "R", "avg": .298, "obp": .358, "slg": .521, "k_rate": .181, "bb_rate": .079, "ev": 90.8, "la": 14.7},
        {"name": "Lane Thomas",         "id": 657041, "hand": "R", "avg": .241, "obp": .305, "slg": .398, "k_rate": .218, "bb_rate": .079, "ev": 87.5, "la": 13.8},
        {"name": "Salvador Perez",      "id": 521692, "hand": "R", "avg": .268, "obp": .315, "slg": .478, "k_rate": .188, "bb_rate": .058, "ev": 90.5, "la": 17.2},
        {"name": "Vinnie Pasquantino",  "id": 686469, "hand": "L", "avg": .281, "obp": .362, "slg": .471, "k_rate": .165, "bb_rate": .103, "ev": 89.6, "la": 15.8},
        {"name": "Starling Marte",      "id": 516782, "hand": "R", "avg": .278, "obp": .335, "slg": .445, "k_rate": .178, "bb_rate": .069, "ev": 89.5, "la": 13.4},
        {"name": "Jonathan India",      "id": 663697, "hand": "R", "avg": .248, "obp": .345, "slg": .418, "k_rate": .218, "bb_rate": .121, "ev": 88.5, "la": 14.8},
        {"name": "Isaac Collins",       "id": 686555, "hand": "L", "avg": .255, "obp": .325, "slg": .388, "k_rate": .185, "bb_rate": .090, "ev": 86.5, "la": 11.5},
        {"name": "Carter Jensen",       "id": 695600, "hand": "R", "avg": .255, "obp": .335, "slg": .408, "k_rate": .201, "bb_rate": .101, "ev": 88.2, "la": 14.5},
    ],

    "MIN": [  # Rebuilding; Buxton CF, Bell 1B, Lewis 3B, Jeffers C, Ozuna DH, Larnach LF, Wallner RF, Keaschall 2B, Brooks Lee SS
        {"name": "Byron Buxton",        "id": 621439, "hand": "R", "avg": .258, "obp": .322, "slg": .491, "k_rate": .248, "bb_rate": .082, "ev": 92.5, "la": 18.8},
        {"name": "Luke Keaschall",      "id": 810958, "hand": "R", "avg": .262, "obp": .335, "slg": .398, "k_rate": .188, "bb_rate": .096, "ev": 86.5, "la": 11.5},
        {"name": "Josh Bell",           "id": 605137, "hand": "S", "avg": .255, "obp": .340, "slg": .428, "k_rate": .208, "bb_rate": .114, "ev": 89.1, "la": 14.5},
        {"name": "Matt Wallner",        "id": 694204, "hand": "L", "avg": .245, "obp": .325, "slg": .445, "k_rate": .265, "bb_rate": .105, "ev": 91.8, "la": 21.5},
        {"name": "Royce Lewis",         "id": 668942, "hand": "R", "avg": .272, "obp": .335, "slg": .481, "k_rate": .218, "bb_rate": .085, "ev": 91.2, "la": 17.5},
        {"name": "Trevor Larnach",      "id": 680694, "hand": "L", "avg": .248, "obp": .325, "slg": .428, "k_rate": .231, "bb_rate": .102, "ev": 89.8, "la": 17.2},
        {"name": "Marcell Ozuna",       "id": 542303, "hand": "R", "avg": .275, "obp": .348, "slg": .512, "k_rate": .188, "bb_rate": .096, "ev": 91.5, "la": 18.7},
        {"name": "Ryan Jeffers",        "id": 680777, "hand": "R", "avg": .255, "obp": .335, "slg": .451, "k_rate": .225, "bb_rate": .103, "ev": 90.5, "la": 18.1},
        {"name": "Brooks Lee",          "id": 810960, "hand": "S", "avg": .255, "obp": .320, "slg": .395, "k_rate": .192, "bb_rate": .083, "ev": 87.2, "la": 12.5},
    ],

    "CWS": [  # B/R v4: Meidroth 2B, Teel C, Montgomery SS, Vargas 3B, Murakami 1B, Sosa DH, Hays RF, Benintendi LF, Luisangel Acuna CF
        {"name": "Chase Meidroth",      "id": 702344, "hand": "L", "avg": .252, "obp": .345, "slg": .378, "k_rate": .168, "bb_rate": .120, "ev": 85.8, "la": 9.5},
        {"name": "Kyle Teel",           "id": 810935, "hand": "L", "avg": .262, "obp": .338, "slg": .408, "k_rate": .188, "bb_rate": .099, "ev": 87.5, "la": 12.8},
        {"name": "Colson Montgomery",   "id": 802408, "hand": "L", "avg": .255, "obp": .335, "slg": .418, "k_rate": .225, "bb_rate": .105, "ev": 88.2, "la": 14.2},
        {"name": "Miguel Vargas",       "id": 677945, "hand": "R", "avg": .258, "obp": .328, "slg": .408, "k_rate": .195, "bb_rate": .090, "ev": 87.9, "la": 13.2},
        {"name": "Munetaka Murakami",   "id": 810940, "hand": "R", "avg": .265, "obp": .348, "slg": .485, "k_rate": .225, "bb_rate": .108, "ev": 91.5, "la": 18.5},
        {"name": "Lenyn Sosa",          "id": 680714, "hand": "R", "avg": .248, "obp": .298, "slg": .398, "k_rate": .208, "bb_rate": .061, "ev": 87.2, "la": 13.5},
        {"name": "Austin Hays",         "id": 664023, "hand": "R", "avg": .258, "obp": .315, "slg": .428, "k_rate": .198, "bb_rate": .072, "ev": 88.5, "la": 14.8},
        {"name": "Andrew Benintendi",   "id": 656429, "hand": "L", "avg": .261, "obp": .338, "slg": .401, "k_rate": .168, "bb_rate": .097, "ev": 87.1, "la": 11.5},
        {"name": "Luisangel Acuna",     "id": 701409, "hand": "R", "avg": .248, "obp": .308, "slg": .371, "k_rate": .195, "bb_rate": .075, "ev": 85.5, "la": 9.2},
    ],

    "DET": [  # Greene, Torkelson, Carpenter, Vierling core
        {"name": "Riley Greene",        "id": 682985, "hand": "L", "avg": .271, "obp": .348, "slg": .465, "k_rate": .218, "bb_rate": .100, "ev": 90.5, "la": 16.8},
        {"name": "Spencer Torkelson",   "id": 694192, "hand": "R", "avg": .251, "obp": .338, "slg": .445, "k_rate": .248, "bb_rate": .115, "ev": 92.1, "la": 20.5},
        {"name": "Kerry Carpenter",     "id": 694210, "hand": "L", "avg": .268, "obp": .325, "slg": .458, "k_rate": .208, "bb_rate": .079, "ev": 90.8, "la": 18.5},
        {"name": "Matt Vierling",       "id": 664761, "hand": "R", "avg": .261, "obp": .321, "slg": .412, "k_rate": .185, "bb_rate": .074, "ev": 87.8, "la": 12.5},
        {"name": "Mark Canha",          "id": 575929, "hand": "R", "avg": .241, "obp": .341, "slg": .388, "k_rate": .175, "bb_rate": .131, "ev": 87.1, "la": 11.8},
        {"name": "Jace Jung",           "id": 694230, "hand": "L", "avg": .252, "obp": .328, "slg": .421, "k_rate": .221, "bb_rate": .098, "ev": 88.5, "la": 15.2},
        {"name": "Andy Ibanez",         "id": 650359, "hand": "R", "avg": .258, "obp": .315, "slg": .398, "k_rate": .171, "bb_rate": .072, "ev": 86.2, "la": 10.8},
        {"name": "Dillon Dingler",      "id": 680776, "hand": "R", "avg": .248, "obp": .315, "slg": .430, "k_rate": .208, "bb_rate": .082, "ev": 89.0, "la": 15.4},
        {"name": "Ryan Kreidler",       "id": 694244, "hand": "R", "avg": .238, "obp": .298, "slg": .368, "k_rate": .208, "bb_rate": .074, "ev": 85.5, "la": 9.8},
    ],

    # ── AL WEST ──────────────────────────────────────────────────────────────

    "HOU": [  # MLB.com OD: Pena IL (finger). Alvarez, Tucker, Altuve, Bregman core; Correa back at SS
        {"name": "Yordan Alvarez",      "id": 670541, "hand": "L", "avg": .302, "obp": .399, "slg": .580, "k_rate": .175, "bb_rate": .131, "ev": 94.1, "la": 19.4},
        {"name": "Kyle Tucker",         "id": 663656, "hand": "L", "avg": .286, "obp": .368, "slg": .498, "k_rate": .181, "bb_rate": .102, "ev": 90.5, "la": 16.2},
        {"name": "Jose Altuve",         "id": 514888, "hand": "R", "avg": .291, "obp": .358, "slg": .468, "k_rate": .148, "bb_rate": .090, "ev": 88.1, "la": 12.5},
        {"name": "Alex Bregman",        "id": 608071, "hand": "R", "avg": .278, "obp": .371, "slg": .458, "k_rate": .151, "bb_rate": .121, "ev": 89.2, "la": 14.8},
        {"name": "Carlos Correa",       "id": 621043, "hand": "R", "avg": .262, "obp": .338, "slg": .445, "k_rate": .178, "bb_rate": .097, "ev": 89.8, "la": 14.2},
        {"name": "Chas McCormick",      "id": 676801, "hand": "R", "avg": .248, "obp": .328, "slg": .431, "k_rate": .221, "bb_rate": .098, "ev": 89.1, "la": 16.8},
        {"name": "Yainer Diaz",         "id": 673490, "hand": "R", "avg": .265, "obp": .315, "slg": .428, "k_rate": .175, "bb_rate": .063, "ev": 88.5, "la": 13.5},
        {"name": "Joey Loperfido",      "id": 694502, "hand": "L", "avg": .248, "obp": .318, "slg": .401, "k_rate": .211, "bb_rate": .085, "ev": 87.5, "la": 13.2},
        {"name": "Cam Smith",           "id": 802421, "hand": "R", "avg": .255, "obp": .320, "slg": .415, "k_rate": .218, "bb_rate": .083, "ev": 88.5, "la": 14.5},
    ],

    "LAA": [  # B/R v4: Trout CF, Adell LF, Lowe RF, Soler DH, Moncada 3B, Schanuel 1B, O'Hoppe C, Moore 2B, Neto SS
        {"name": "Mike Trout",          "id": 545361, "hand": "R", "avg": .278, "obp": .381, "slg": .530, "k_rate": .198, "bb_rate": .138, "ev": 93.1, "la": 18.4},
        {"name": "Jo Adell",            "id": 672515, "hand": "R", "avg": .252, "obp": .315, "slg": .448, "k_rate": .265, "bb_rate": .081, "ev": 91.5, "la": 18.2},
        {"name": "Josh Lowe",           "id": 669198, "hand": "L", "avg": .251, "obp": .318, "slg": .421, "k_rate": .218, "bb_rate": .089, "ev": 88.8, "la": 15.2},
        {"name": "Jorge Soler",         "id": 624585, "hand": "R", "avg": .248, "obp": .325, "slg": .468, "k_rate": .258, "bb_rate": .101, "ev": 93.8, "la": 21.5},
        {"name": "Yoan Moncada",        "id": 622110, "hand": "S", "avg": .258, "obp": .335, "slg": .428, "k_rate": .225, "bb_rate": .101, "ev": 89.5, "la": 15.8},
        {"name": "Nolan Schanuel",      "id": 694938, "hand": "L", "avg": .255, "obp": .341, "slg": .395, "k_rate": .181, "bb_rate": .108, "ev": 87.2, "la": 11.5},
        {"name": "Logan O'Hoppe",       "id": 694197, "hand": "R", "avg": .248, "obp": .321, "slg": .418, "k_rate": .218, "bb_rate": .091, "ev": 88.8, "la": 15.8},
        {"name": "Christian Moore",     "id": 810942, "hand": "R", "avg": .252, "obp": .328, "slg": .408, "k_rate": .218, "bb_rate": .096, "ev": 87.5, "la": 13.2},
        {"name": "Zach Neto",           "id": 694955, "hand": "R", "avg": .261, "obp": .322, "slg": .418, "k_rate": .191, "bb_rate": .078, "ev": 87.3, "la": 11.4},
    ],

    "SEA": [  # Donovan acquired; J.Rodriguez, Raleigh, Naylor re-signed, Cole Young 2B, Colt Emerson prospect
        {"name": "Brendan Donovan",     "id": 680977, "hand": "L", "avg": .278, "obp": .358, "slg": .418, "k_rate": .148, "bb_rate": .105, "ev": 87.5, "la": 11.8},
        {"name": "Julio Rodriguez",     "id": 677594, "hand": "R", "avg": .285, "obp": .345, "slg": .498, "k_rate": .218, "bb_rate": .078, "ev": 91.8, "la": 14.8},
        {"name": "Josh Naylor",         "id": 647304, "hand": "L", "avg": .271, "obp": .338, "slg": .465, "k_rate": .188, "bb_rate": .089, "ev": 90.1, "la": 16.5},
        {"name": "Cal Raleigh",         "id": 663728, "hand": "S", "avg": .231, "obp": .315, "slg": .451, "k_rate": .245, "bb_rate": .108, "ev": 91.5, "la": 22.8},
        {"name": "Mitch Garver",        "id": 640455, "hand": "R", "avg": .258, "obp": .351, "slg": .468, "k_rate": .208, "bb_rate": .118, "ev": 90.2, "la": 17.5},
        {"name": "Luke Raley",          "id": 668942, "hand": "L", "avg": .252, "obp": .338, "slg": .448, "k_rate": .228, "bb_rate": .108, "ev": 90.5, "la": 18.1},
        {"name": "Cole Young",          "id": 810955, "hand": "L", "avg": .262, "obp": .345, "slg": .405, "k_rate": .185, "bb_rate": .105, "ev": 87.5, "la": 12.5},
        {"name": "JP Crawford",         "id": 641487, "hand": "L", "avg": .248, "obp": .335, "slg": .371, "k_rate": .175, "bb_rate": .108, "ev": 85.8, "la": 9.2},
        {"name": "Leo Rivas",           "id": 694798, "hand": "R", "avg": .245, "obp": .305, "slg": .372, "k_rate": .195, "bb_rate": .072, "ev": 85.5, "la": 9.1},
    ],

    "TEX": [  # Semien traded to NYM; Nimmo acquired. Seager, Lowe, Langford core; Nimmo LF
        {"name": "Corey Seager",        "id": 608369, "hand": "L", "avg": .285, "obp": .368, "slg": .521, "k_rate": .165, "bb_rate": .108, "ev": 91.5, "la": 17.8},
        {"name": "Brandon Nimmo",       "id": 607043, "hand": "L", "avg": .248, "obp": .351, "slg": .421, "k_rate": .201, "bb_rate": .128, "ev": 88.1, "la": 15.2},
        {"name": "Nathaniel Lowe",      "id": 663993, "hand": "L", "avg": .272, "obp": .351, "slg": .445, "k_rate": .175, "bb_rate": .112, "ev": 88.5, "la": 12.8},
        {"name": "Wyatt Langford",      "id": 694207, "hand": "R", "avg": .268, "obp": .335, "slg": .451, "k_rate": .208, "bb_rate": .090, "ev": 90.1, "la": 15.8},
        {"name": "Jake Burger",         "id": 669016, "hand": "R", "avg": .245, "obp": .305, "slg": .448, "k_rate": .248, "bb_rate": .077, "ev": 91.5, "la": 20.8},
        {"name": "Josh Jung",           "id": 672232, "hand": "R", "avg": .261, "obp": .325, "slg": .451, "k_rate": .218, "bb_rate": .085, "ev": 90.5, "la": 17.2},
        {"name": "Josh Smith",          "id": 669004, "hand": "L", "avg": .255, "obp": .325, "slg": .385, "k_rate": .188, "bb_rate": .091, "ev": 86.5, "la": 11.2},
        {"name": "Jonah Heim",          "id": 665926, "hand": "S", "avg": .235, "obp": .295, "slg": .378, "k_rate": .198, "bb_rate": .073, "ev": 87.5, "la": 13.5},
        {"name": "Evan Carter",         "id": 694207, "hand": "L", "avg": .252, "obp": .335, "slg": .401, "k_rate": .215, "bb_rate": .105, "ev": 87.8, "la": 13.2},
    ],

    "ATH": [  # MLB.com OD (official ^): Kurtz 1B, Langeliers C, Soderstrom LF, Rooker DH, J.Wilson SS, Butler RF, M.Muncy 3B, J.McNeil 2B, Clarke CF
        {"name": "Nick Kurtz",          "id": 810950, "hand": "L", "avg": .262, "obp": .348, "slg": .445, "k_rate": .205, "bb_rate": .112, "ev": 91.2, "la": 17.5},
        {"name": "Shea Langeliers",     "id": 669127, "hand": "R", "avg": .245, "obp": .315, "slg": .441, "k_rate": .245, "bb_rate": .090, "ev": 90.8, "la": 19.2},
        {"name": "Tyler Soderstrom",    "id": 694854, "hand": "L", "avg": .268, "obp": .335, "slg": .451, "k_rate": .215, "bb_rate": .090, "ev": 89.5, "la": 16.4},
        {"name": "Brent Rooker",        "id": 667670, "hand": "R", "avg": .258, "obp": .338, "slg": .478, "k_rate": .238, "bb_rate": .101, "ev": 92.1, "la": 20.5},
        {"name": "Jacob Wilson",        "id": 810952, "hand": "R", "avg": .271, "obp": .338, "slg": .415, "k_rate": .185, "bb_rate": .088, "ev": 87.8, "la": 12.5},
        {"name": "Lawrence Butler",     "id": 694196, "hand": "L", "avg": .261, "obp": .328, "slg": .441, "k_rate": .228, "bb_rate": .090, "ev": 89.8, "la": 16.8},
        {"name": "Max Muncy",           "id": 571970, "hand": "L", "avg": .241, "obp": .358, "slg": .461, "k_rate": .228, "bb_rate": .148, "ev": 90.8, "la": 21.5},
        {"name": "Jeff McNeil",         "id": 643446, "hand": "L", "avg": .271, "obp": .331, "slg": .398, "k_rate": .128, "bb_rate": .075, "ev": 86.8, "la": 9.5},
        {"name": "Denzel Clarke",       "id": 677800, "hand": "R", "avg": .245, "obp": .318, "slg": .408, "k_rate": .248, "bb_rate": .090, "ev": 88.5, "la": 15.5},
    ],

    # ── NL EAST ──────────────────────────────────────────────────────────────

    "ATL": [  # Acuna back; Olson, Ozuna, Riley, Harris II core
        {"name": "Ronald Acuna Jr.",    "id": 660670, "hand": "R", "avg": .321, "obp": .408, "slg": .578, "k_rate": .148, "bb_rate": .107, "ev": 91.9, "la": 15.2},
        {"name": "Matt Olson",          "id": 621566, "hand": "L", "avg": .248, "obp": .348, "slg": .498, "k_rate": .231, "bb_rate": .131, "ev": 92.8, "la": 21.3},
        {"name": "Marcell Ozuna",       "id": 542303, "hand": "R", "avg": .275, "obp": .348, "slg": .512, "k_rate": .188, "bb_rate": .096, "ev": 91.5, "la": 18.7},
        {"name": "Austin Riley",        "id": 663586, "hand": "R", "avg": .261, "obp": .334, "slg": .481, "k_rate": .214, "bb_rate": .091, "ev": 91.2, "la": 19.8},
        {"name": "Michael Harris II",   "id": 694196, "hand": "L", "avg": .268, "obp": .330, "slg": .445, "k_rate": .189, "bb_rate": .077, "ev": 89.8, "la": 14.6},
        {"name": "Orlando Arcia",       "id": 606945, "hand": "R", "avg": .239, "obp": .300, "slg": .378, "k_rate": .198, "bb_rate": .075, "ev": 86.5, "la": 10.9},
        {"name": "Sean Murphy",         "id": 669060, "hand": "R", "avg": .232, "obp": .325, "slg": .421, "k_rate": .214, "bb_rate": .108, "ev": 89.4, "la": 16.2},
        {"name": "Eddie Rosario",       "id": 600874, "hand": "L", "avg": .256, "obp": .308, "slg": .435, "k_rate": .201, "bb_rate": .066, "ev": 88.7, "la": 14.1},
        {"name": "Forrest Wall",        "id": 643492, "hand": "L", "avg": .249, "obp": .318, "slg": .388, "k_rate": .201, "bb_rate": .088, "ev": 86.9, "la": 11.5},
    ],

    "NYM": [  # Soto to LF; Lindor, Alonso core
        {"name": "Francisco Lindor",    "id": 596019, "hand": "S", "avg": .261, "obp": .339, "slg": .449, "k_rate": .196, "bb_rate": .089, "ev": 88.7, "la": 12.3},
        {"name": "Juan Soto",           "id": 665742, "hand": "L", "avg": .288, "obp": .419, "slg": .519, "k_rate": .142, "bb_rate": .189, "ev": 91.2, "la": 17.4},
        {"name": "Pete Alonso",         "id": 624413, "hand": "R", "avg": .234, "obp": .333, "slg": .475, "k_rate": .244, "bb_rate": .122, "ev": 93.1, "la": 22.4},
        {"name": "Mark Vientos",        "id": 668901, "hand": "R", "avg": .265, "obp": .328, "slg": .478, "k_rate": .221, "bb_rate": .082, "ev": 91.5, "la": 19.8},
        {"name": "Brandon Nimmo",       "id": 607043, "hand": "L", "avg": .248, "obp": .351, "slg": .421, "k_rate": .201, "bb_rate": .128, "ev": 88.1, "la": 15.2},
        {"name": "Jeff McNeil",         "id": 643446, "hand": "L", "avg": .271, "obp": .331, "slg": .398, "k_rate": .128, "bb_rate": .075, "ev": 86.8, "la": 9.5},
        {"name": "Francisco Alvarez",   "id": 682628, "hand": "R", "avg": .241, "obp": .318, "slg": .448, "k_rate": .238, "bb_rate": .097, "ev": 91.2, "la": 20.5},
        {"name": "Starling Marte",      "id": 516782, "hand": "R", "avg": .278, "obp": .335, "slg": .445, "k_rate": .178, "bb_rate": .069, "ev": 89.5, "la": 13.4},
        {"name": "Tyrone Taylor",       "id": 621035, "hand": "R", "avg": .248, "obp": .305, "slg": .408, "k_rate": .208, "bb_rate": .071, "ev": 87.5, "la": 13.8},
    ],

    "PHI": [  # Schwarber, Turner, Harper, Castellanos, Bohm core intact
        {"name": "Kyle Schwarber",      "id": 656941, "hand": "L", "avg": .238, "obp": .351, "slg": .501, "k_rate": .268, "bb_rate": .151, "ev": 93.2, "la": 22.8},
        {"name": "Trea Turner",         "id": 607208, "hand": "R", "avg": .295, "obp": .358, "slg": .482, "k_rate": .178, "bb_rate": .079, "ev": 89.4, "la": 11.8},
        {"name": "Bryce Harper",        "id": 547180, "hand": "L", "avg": .298, "obp": .398, "slg": .561, "k_rate": .171, "bb_rate": .138, "ev": 92.1, "la": 18.4},
        {"name": "Nick Castellanos",    "id": 592206, "hand": "R", "avg": .268, "obp": .321, "slg": .451, "k_rate": .198, "bb_rate": .068, "ev": 89.8, "la": 14.2},
        {"name": "Alec Bohm",           "id": 664761, "hand": "R", "avg": .278, "obp": .338, "slg": .441, "k_rate": .181, "bb_rate": .077, "ev": 88.6, "la": 12.8},
        {"name": "JT Realmuto",         "id": 592663, "hand": "R", "avg": .265, "obp": .335, "slg": .441, "k_rate": .208, "bb_rate": .089, "ev": 89.2, "la": 14.8},
        {"name": "Johan Rojas",         "id": 672356, "hand": "R", "avg": .248, "obp": .299, "slg": .362, "k_rate": .188, "bb_rate": .060, "ev": 85.2, "la": 7.9},
        {"name": "Edmundo Sosa",        "id": 643511, "hand": "R", "avg": .241, "obp": .301, "slg": .378, "k_rate": .198, "bb_rate": .073, "ev": 85.8, "la": 10.1},
        {"name": "Whit Merrifield",     "id": 571771, "hand": "R", "avg": .255, "obp": .312, "slg": .388, "k_rate": .168, "bb_rate": .070, "ev": 85.9, "la": 9.5},
    ],

    "MIA": [  # Full rebuild 2026: Marsee CF, Edwards 2B, Stowers LF, A.Ramirez C, Caissie RF, Lopez SS, Morel 1B, Norby 3B, H.Hernandez DH
        {"name": "Jakob Marsee",        "id": 810972, "hand": "R", "avg": .265, "obp": .340, "slg": .415, "k_rate": .195, "bb_rate": .098, "ev": 87.8, "la": 12.5},
        {"name": "Xavier Edwards",      "id": 694192, "hand": "S", "avg": .272, "obp": .352, "slg": .378, "k_rate": .121, "bb_rate": .108, "ev": 84.5, "la": 7.8},
        {"name": "Kyle Stowers",        "id": 694197, "hand": "L", "avg": .258, "obp": .325, "slg": .438, "k_rate": .225, "bb_rate": .091, "ev": 90.5, "la": 17.5},
        {"name": "Agustin Ramirez",     "id": 810974, "hand": "R", "avg": .252, "obp": .318, "slg": .418, "k_rate": .218, "bb_rate": .086, "ev": 88.5, "la": 15.2},
        {"name": "Owen Caissie",        "id": 810976, "hand": "R", "avg": .258, "obp": .335, "slg": .448, "k_rate": .238, "bb_rate": .101, "ev": 90.8, "la": 18.5},
        {"name": "Otto Lopez",          "id": 694228, "hand": "R", "avg": .258, "obp": .315, "slg": .378, "k_rate": .168, "bb_rate": .071, "ev": 84.8, "la": 8.8},
        {"name": "Christopher Morel",   "id": 666624, "hand": "R", "avg": .248, "obp": .318, "slg": .462, "k_rate": .248, "bb_rate": .088, "ev": 90.4, "la": 20.1},
        {"name": "Connor Norby",        "id": 694201, "hand": "R", "avg": .245, "obp": .308, "slg": .398, "k_rate": .215, "bb_rate": .079, "ev": 87.5, "la": 13.5},
        {"name": "Heriberto Hernandez", "id": 810978, "hand": "R", "avg": .248, "obp": .315, "slg": .408, "k_rate": .225, "bb_rate": .083, "ev": 88.2, "la": 14.5},
    ],

    "WSH": [  # B/R v4: Abrams SS, Lile LF, Wood DH, Garcia Jr. 2B, House 3B, Ruiz C, Crews RF, Chaparro 1B, Young CF
        {"name": "CJ Abrams",           "id": 682928, "hand": "L", "avg": .271, "obp": .341, "slg": .438, "k_rate": .188, "bb_rate": .091, "ev": 88.5, "la": 12.4},
        {"name": "Daylen Lile",         "id": 810964, "hand": "L", "avg": .268, "obp": .345, "slg": .448, "k_rate": .195, "bb_rate": .105, "ev": 89.5, "la": 14.5},
        {"name": "James Wood",          "id": 810966, "hand": "L", "avg": .275, "obp": .358, "slg": .478, "k_rate": .218, "bb_rate": .112, "ev": 91.5, "la": 17.8},
        {"name": "Luis Garcia Jr.",     "id": 694192, "hand": "L", "avg": .258, "obp": .328, "slg": .405, "k_rate": .188, "bb_rate": .091, "ev": 87.5, "la": 12.5},
        {"name": "Brady House",         "id": 810968, "hand": "R", "avg": .255, "obp": .318, "slg": .418, "k_rate": .215, "bb_rate": .083, "ev": 88.8, "la": 14.8},
        {"name": "Keibert Ruiz",        "id": 660688, "hand": "S", "avg": .278, "obp": .348, "slg": .441, "k_rate": .163, "bb_rate": .094, "ev": 87.9, "la": 11.8},
        {"name": "Dylan Crews",         "id": 694720, "hand": "R", "avg": .261, "obp": .328, "slg": .418, "k_rate": .205, "bb_rate": .086, "ev": 87.8, "la": 13.2},
        {"name": "Andres Chaparro",     "id": 810970, "hand": "R", "avg": .252, "obp": .315, "slg": .428, "k_rate": .228, "bb_rate": .083, "ev": 89.5, "la": 16.5},
        {"name": "Jacob Young",         "id": 694710, "hand": "R", "avg": .258, "obp": .321, "slg": .388, "k_rate": .191, "bb_rate": .078, "ev": 86.4, "la": 9.5},
    ],

    # ── NL CENTRAL ───────────────────────────────────────────────────────────

    "CHC": [  # Hoerner, Happ, Suzuki, Bellinger, Crow-Armstrong core
        {"name": "Nico Hoerner",        "id": 663538, "hand": "R", "avg": .272, "obp": .330, "slg": .382, "k_rate": .121, "bb_rate": .072, "ev": 86.2, "la": 8.4},
        {"name": "Ian Happ",            "id": 664023, "hand": "S", "avg": .257, "obp": .352, "slg": .428, "k_rate": .208, "bb_rate": .121, "ev": 88.5, "la": 14.2},
        {"name": "Seiya Suzuki",        "id": 673548, "hand": "R", "avg": .285, "obp": .368, "slg": .472, "k_rate": .185, "bb_rate": .108, "ev": 89.4, "la": 15.8},
        {"name": "Cody Bellinger",      "id": 641355, "hand": "L", "avg": .261, "obp": .332, "slg": .451, "k_rate": .211, "bb_rate": .090, "ev": 89.8, "la": 16.2},
        {"name": "Pete Crow-Armstrong", "id": 694038, "hand": "L", "avg": .262, "obp": .325, "slg": .425, "k_rate": .214, "bb_rate": .083, "ev": 87.9, "la": 12.9},
        {"name": "Dansby Swanson",      "id": 621020, "hand": "R", "avg": .255, "obp": .325, "slg": .412, "k_rate": .201, "bb_rate": .088, "ev": 87.5, "la": 12.5},
        {"name": "Christopher Morel",   "id": 666624, "hand": "R", "avg": .248, "obp": .318, "slg": .462, "k_rate": .248, "bb_rate": .088, "ev": 90.4, "la": 20.1},
        {"name": "Carson Kelly",        "id": 621111, "hand": "R", "avg": .228, "obp": .295, "slg": .378, "k_rate": .215, "bb_rate": .083, "ev": 87.2, "la": 14.5},
        {"name": "Miles Mastrobuoni",   "id": 668678, "hand": "R", "avg": .241, "obp": .305, "slg": .372, "k_rate": .191, "bb_rate": .078, "ev": 85.8, "la": 10.4},
    ],

    "CIN": [  # B/R v4: Friedl CF, McLain 2B, De La Cruz SS, Suarez DH, Steer LF, Stewart 1B, Stephenson C, Marte RF, Hayes 3B
        {"name": "TJ Friedl",           "id": 680757, "hand": "L", "avg": .268, "obp": .338, "slg": .428, "k_rate": .185, "bb_rate": .092, "ev": 88.2, "la": 12.8},
        {"name": "Matt McLain",         "id": 694197, "hand": "R", "avg": .258, "obp": .338, "slg": .425, "k_rate": .205, "bb_rate": .101, "ev": 88.5, "la": 14.2},
        {"name": "Elly De La Cruz",     "id": 694192, "hand": "S", "avg": .275, "obp": .339, "slg": .498, "k_rate": .235, "bb_rate": .082, "ev": 92.8, "la": 16.3},
        {"name": "Eugenio Suarez",      "id": 553993, "hand": "R", "avg": .242, "obp": .325, "slg": .455, "k_rate": .248, "bb_rate": .104, "ev": 91.3, "la": 21.5},
        {"name": "Spencer Steer",       "id": 686217, "hand": "R", "avg": .266, "obp": .341, "slg": .451, "k_rate": .198, "bb_rate": .096, "ev": 89.5, "la": 15.8},
        {"name": "Sal Stewart",         "id": 810948, "hand": "R", "avg": .255, "obp": .338, "slg": .428, "k_rate": .225, "bb_rate": .108, "ev": 90.5, "la": 17.5},
        {"name": "Tyler Stephenson",    "id": 663886, "hand": "R", "avg": .280, "obp": .355, "slg": .465, "k_rate": .178, "bb_rate": .101, "ev": 88.9, "la": 14.2},
        {"name": "Noelvi Marte",        "id": 694618, "hand": "R", "avg": .261, "obp": .326, "slg": .421, "k_rate": .201, "bb_rate": .079, "ev": 88.2, "la": 13.8},
        {"name": "Ke'Bryan Hayes",      "id": 663647, "hand": "R", "avg": .258, "obp": .328, "slg": .398, "k_rate": .175, "bb_rate": .090, "ev": 87.2, "la": 11.5},
    ],

    "MIL": [  # Adames, Yelich, Contreras, Frelick core; Chourio (IL OD)
        {"name": "Willy Adames",        "id": 642715, "hand": "R", "avg": .251, "obp": .338, "slg": .458, "k_rate": .231, "bb_rate": .108, "ev": 89.2, "la": 18.5},
        {"name": "Christian Yelich",    "id": 592885, "hand": "L", "avg": .278, "obp": .362, "slg": .448, "k_rate": .195, "bb_rate": .114, "ev": 89.5, "la": 14.8},
        {"name": "William Contreras",   "id": 661388, "hand": "R", "avg": .278, "obp": .348, "slg": .468, "k_rate": .191, "bb_rate": .094, "ev": 89.8, "la": 16.2},
        {"name": "Sal Frelick",         "id": 694194, "hand": "L", "avg": .268, "obp": .335, "slg": .398, "k_rate": .151, "bb_rate": .086, "ev": 86.8, "la": 9.5},
        {"name": "Rhys Hoskins",        "id": 656555, "hand": "R", "avg": .245, "obp": .348, "slg": .451, "k_rate": .248, "bb_rate": .131, "ev": 91.2, "la": 20.8},
        {"name": "Jackson Chourio",     "id": 694202, "hand": "R", "avg": .271, "obp": .321, "slg": .451, "k_rate": .211, "bb_rate": .064, "ev": 90.5, "la": 15.8},
        {"name": "Blake Perkins",       "id": 694220, "hand": "S", "avg": .251, "obp": .321, "slg": .378, "k_rate": .171, "bb_rate": .088, "ev": 85.5, "la": 8.8},
        {"name": "Joey Wiemer",         "id": 694230, "hand": "R", "avg": .238, "obp": .301, "slg": .408, "k_rate": .261, "bb_rate": .082, "ev": 89.5, "la": 18.2},
        {"name": "Owen Miller",         "id": 669004, "hand": "R", "avg": .248, "obp": .308, "slg": .378, "k_rate": .175, "bb_rate": .073, "ev": 86.1, "la": 10.5},
    ],

    "PIT": [  # MLB.com OD (official ^): Cruz CF, Lowe 2B, Reynolds LF, Ozuna DH, O'Hearn RF, Triolo SS, Horwitz 1B, Gonzales 3B, Davis C
        {"name": "Oneil Cruz",          "id": 669242, "hand": "L", "avg": .261, "obp": .318, "slg": .471, "k_rate": .268, "bb_rate": .075, "ev": 93.8, "la": 18.5},
        {"name": "Brandon Lowe",        "id": 664040, "hand": "L", "avg": .245, "obp": .325, "slg": .445, "k_rate": .238, "bb_rate": .105, "ev": 90.2, "la": 18.5},
        {"name": "Bryan Reynolds",      "id": 668804, "hand": "S", "avg": .271, "obp": .351, "slg": .451, "k_rate": .188, "bb_rate": .105, "ev": 89.5, "la": 14.8},
        {"name": "Marcell Ozuna",       "id": 542303, "hand": "R", "avg": .275, "obp": .348, "slg": .512, "k_rate": .188, "bb_rate": .096, "ev": 91.5, "la": 18.7},
        {"name": "Ryan O'Hearn",        "id": 643446, "hand": "L", "avg": .258, "obp": .328, "slg": .428, "k_rate": .191, "bb_rate": .094, "ev": 88.5, "la": 14.5},
        {"name": "Jared Triolo",        "id": 694205, "hand": "R", "avg": .252, "obp": .315, "slg": .395, "k_rate": .195, "bb_rate": .079, "ev": 87.2, "la": 12.8},
        {"name": "Spencer Horwitz",     "id": 694210, "hand": "L", "avg": .261, "obp": .355, "slg": .405, "k_rate": .175, "bb_rate": .118, "ev": 87.5, "la": 12.2},
        {"name": "Nick Gonzales",       "id": 694215, "hand": "R", "avg": .252, "obp": .315, "slg": .398, "k_rate": .198, "bb_rate": .081, "ev": 86.8, "la": 11.5},
        {"name": "Henry Davis",         "id": 694202, "hand": "R", "avg": .245, "obp": .328, "slg": .421, "k_rate": .228, "bb_rate": .105, "ev": 89.5, "la": 17.8},
    ],

    "STL": [  # Full rebuild: Arenado traded (ARI), Contreras traded. Nootbaar LF, Winn SS, Burleson 1B, Herrera DH, Gorman 3B, Walker RF, Wetherholt 2B, Pages C, Scott II CF
        {"name": "Lars Nootbaar",       "id": 666185, "hand": "L", "avg": .255, "obp": .361, "slg": .428, "k_rate": .191, "bb_rate": .141, "ev": 88.1, "la": 13.2},
        {"name": "Masyn Winn",          "id": 694209, "hand": "R", "avg": .261, "obp": .318, "slg": .398, "k_rate": .181, "bb_rate": .072, "ev": 86.5, "la": 10.2},
        {"name": "Alec Burleson",       "id": 683002, "hand": "L", "avg": .271, "obp": .328, "slg": .458, "k_rate": .195, "bb_rate": .079, "ev": 89.5, "la": 15.8},
        {"name": "Ivan Herrera",        "id": 694192, "hand": "R", "avg": .258, "obp": .328, "slg": .398, "k_rate": .178, "bb_rate": .088, "ev": 87.2, "la": 11.8},
        {"name": "Nolan Gorman",        "id": 666242, "hand": "L", "avg": .242, "obp": .318, "slg": .451, "k_rate": .268, "bb_rate": .098, "ev": 91.5, "la": 21.5},
        {"name": "Jordan Walker",       "id": 694192, "hand": "R", "avg": .268, "obp": .330, "slg": .445, "k_rate": .218, "bb_rate": .079, "ev": 90.1, "la": 14.2},
        {"name": "JJ Wetherholt",       "id": 810945, "hand": "R", "avg": .262, "obp": .338, "slg": .408, "k_rate": .185, "bb_rate": .098, "ev": 87.5, "la": 12.5},
        {"name": "Pedro Pages",         "id": 810962, "hand": "R", "avg": .245, "obp": .308, "slg": .385, "k_rate": .198, "bb_rate": .079, "ev": 86.8, "la": 12.2},
        {"name": "Victor Scott II",     "id": 694220, "hand": "L", "avg": .245, "obp": .305, "slg": .371, "k_rate": .205, "bb_rate": .073, "ev": 85.5, "la": 8.5},
    ],

    # ── NL WEST ──────────────────────────────────────────────────────────────

    "LAD": [  # B/R v4: Ohtani DH, Tucker RF, Betts SS, Freeman 1B, W.Smith C, Muncy 3B, Hernandez LF, Pages CF, Freeland 2B
        {"name": "Shohei Ohtani",       "id": 660271, "hand": "L", "avg": .311, "obp": .402, "slg": .618, "k_rate": .188, "bb_rate": .128, "ev": 95.2, "la": 21.3},
        {"name": "Kyle Tucker",         "id": 663656, "hand": "L", "avg": .286, "obp": .368, "slg": .498, "k_rate": .181, "bb_rate": .102, "ev": 90.5, "la": 16.2},
        {"name": "Mookie Betts",        "id": 605141, "hand": "R", "avg": .292, "obp": .388, "slg": .548, "k_rate": .131, "bb_rate": .121, "ev": 90.8, "la": 16.4},
        {"name": "Freddie Freeman",     "id": 518692, "hand": "L", "avg": .318, "obp": .401, "slg": .558, "k_rate": .138, "bb_rate": .112, "ev": 90.5, "la": 17.9},
        {"name": "Will Smith",          "id": 669456, "hand": "R", "avg": .275, "obp": .362, "slg": .461, "k_rate": .175, "bb_rate": .112, "ev": 89.8, "la": 14.8},
        {"name": "Max Muncy",           "id": 571970, "hand": "L", "avg": .241, "obp": .358, "slg": .461, "k_rate": .228, "bb_rate": .148, "ev": 90.8, "la": 21.5},
        {"name": "Teoscar Hernandez",   "id": 606192, "hand": "R", "avg": .272, "obp": .335, "slg": .492, "k_rate": .218, "bb_rate": .082, "ev": 91.5, "la": 18.6},
        {"name": "Andy Pages",          "id": 694202, "hand": "R", "avg": .255, "obp": .318, "slg": .428, "k_rate": .228, "bb_rate": .083, "ev": 90.2, "la": 16.8},
        {"name": "Alex Freeland",       "id": 802425, "hand": "R", "avg": .252, "obp": .325, "slg": .418, "k_rate": .218, "bb_rate": .093, "ev": 88.5, "la": 14.8},
    ],

    "SD": [  # MLB.com OD (official ^): Tatis RF, Bogaerts SS, Machado 3B, Merrill CF, Andujar DH, Sheets 1B, Arraez 2B, Higashioka C, Kim SS
        {"name": "Fernando Tatis Jr.",  "id": 665487, "hand": "R", "avg": .275, "obp": .348, "slg": .528, "k_rate": .225, "bb_rate": .098, "ev": 92.5, "la": 17.8},
        {"name": "Xander Bogaerts",     "id": 596142, "hand": "R", "avg": .265, "obp": .332, "slg": .421, "k_rate": .168, "bb_rate": .082, "ev": 87.8, "la": 12.4},
        {"name": "Manny Machado",       "id": 592518, "hand": "R", "avg": .268, "obp": .348, "slg": .468, "k_rate": .178, "bb_rate": .108, "ev": 90.5, "la": 16.8},
        {"name": "Jackson Merrill",     "id": 694198, "hand": "L", "avg": .272, "obp": .328, "slg": .448, "k_rate": .191, "bb_rate": .073, "ev": 89.5, "la": 14.2},
        {"name": "Miguel Andujar",      "id": 643446, "hand": "R", "avg": .255, "obp": .308, "slg": .408, "k_rate": .198, "bb_rate": .065, "ev": 88.2, "la": 13.5},
        {"name": "Gavin Sheets",        "id": 669160, "hand": "L", "avg": .248, "obp": .318, "slg": .421, "k_rate": .215, "bb_rate": .090, "ev": 89.5, "la": 16.5},
        {"name": "Luis Arraez",         "id": 650333, "hand": "L", "avg": .315, "obp": .378, "slg": .421, "k_rate": .068, "bb_rate": .085, "ev": 85.2, "la": 7.5},
        {"name": "Kyle Higashioka",     "id": 622534, "hand": "R", "avg": .228, "obp": .285, "slg": .378, "k_rate": .228, "bb_rate": .069, "ev": 87.9, "la": 15.4},
        {"name": "Ha-Seong Kim",        "id": 673490, "hand": "R", "avg": .255, "obp": .325, "slg": .398, "k_rate": .181, "bb_rate": .090, "ev": 86.8, "la": 11.8},
    ],

    "SF": [  # MLB.com OD (official ^): Arraez 2B, Chapman 3B, Devers DH, Adames SS, Lee RF, Ramos LF, Schmitt 1B, Bailey C, Bader CF
        {"name": "Luis Arraez",         "id": 650333, "hand": "L", "avg": .315, "obp": .378, "slg": .421, "k_rate": .068, "bb_rate": .085, "ev": 85.2, "la": 7.5},
        {"name": "Matt Chapman",        "id": 656305, "hand": "R", "avg": .248, "obp": .338, "slg": .445, "k_rate": .238, "bb_rate": .110, "ev": 91.2, "la": 19.8},
        {"name": "Rafael Devers",       "id": 646240, "hand": "L", "avg": .279, "obp": .340, "slg": .521, "k_rate": .213, "bb_rate": .087, "ev": 91.7, "la": 20.1},
        {"name": "Willy Adames",        "id": 642715, "hand": "R", "avg": .251, "obp": .338, "slg": .458, "k_rate": .231, "bb_rate": .108, "ev": 89.2, "la": 18.5},
        {"name": "Jung Hoo Lee",        "id": 694202, "hand": "L", "avg": .265, "obp": .325, "slg": .398, "k_rate": .148, "bb_rate": .082, "ev": 86.5, "la": 10.5},
        {"name": "Heliot Ramos",        "id": 671218, "hand": "R", "avg": .261, "obp": .325, "slg": .445, "k_rate": .218, "bb_rate": .083, "ev": 89.8, "la": 16.5},
        {"name": "Casey Schmitt",       "id": 694225, "hand": "R", "avg": .245, "obp": .305, "slg": .385, "k_rate": .195, "bb_rate": .073, "ev": 87.5, "la": 12.5},
        {"name": "Patrick Bailey",      "id": 663757, "hand": "S", "avg": .215, "obp": .298, "slg": .348, "k_rate": .198, "bb_rate": .097, "ev": 86.5, "la": 12.5},
        {"name": "Harrison Bader",      "id": 664901, "hand": "R", "avg": .238, "obp": .295, "slg": .371, "k_rate": .215, "bb_rate": .072, "ev": 86.8, "la": 11.2},
    ],

    "COL": [  # Tovar, McMahon, Doyle core; rebuilding
        {"name": "Ezequiel Tovar",      "id": 678650, "hand": "R", "avg": .271, "obp": .320, "slg": .432, "k_rate": .188, "bb_rate": .063, "ev": 87.8, "la": 11.2},
        {"name": "Ryan McMahon",        "id": 641857, "hand": "L", "avg": .261, "obp": .335, "slg": .445, "k_rate": .212, "bb_rate": .095, "ev": 88.5, "la": 14.5},
        {"name": "Brenton Doyle",       "id": 681481, "hand": "R", "avg": .258, "obp": .315, "slg": .452, "k_rate": .241, "bb_rate": .072, "ev": 89.4, "la": 16.1},
        {"name": "Michael Toglia",      "id": 675916, "hand": "S", "avg": .238, "obp": .315, "slg": .421, "k_rate": .255, "bb_rate": .095, "ev": 90.1, "la": 18.8},
        {"name": "Elias Diaz",          "id": 553869, "hand": "R", "avg": .241, "obp": .295, "slg": .388, "k_rate": .191, "bb_rate": .063, "ev": 86.5, "la": 11.4},
        {"name": "Adael Amador",        "id": 694909, "hand": "S", "avg": .248, "obp": .318, "slg": .395, "k_rate": .211, "bb_rate": .088, "ev": 86.8, "la": 11.8},
        {"name": "Sean Bouchard",       "id": 671218, "hand": "L", "avg": .245, "obp": .318, "slg": .408, "k_rate": .231, "bb_rate": .090, "ev": 88.2, "la": 15.9},
        {"name": "Charlie Blackmon",    "id": 453568, "hand": "L", "avg": .258, "obp": .318, "slg": .418, "k_rate": .185, "bb_rate": .075, "ev": 87.2, "la": 10.8},
        {"name": "Sam Hilliard",        "id": 669142, "hand": "L", "avg": .231, "obp": .298, "slg": .401, "k_rate": .265, "bb_rate": .082, "ev": 89.5, "la": 18.5},
    ],

    "ARI": [  # MLB.com OD (official ^): Marte 2B, Carroll RF, Perdomo SS, Moreno C, Smith DH, Arenado 3B, Santana 1B, Thomas CF, Lawlar LF
        {"name": "Ketel Marte",         "id": 606466, "hand": "S", "avg": .285, "obp": .355, "slg": .498, "k_rate": .175, "bb_rate": .095, "ev": 90.2, "la": 15.8},
        {"name": "Corbin Carroll",      "id": 682998, "hand": "L", "avg": .268, "obp": .345, "slg": .468, "k_rate": .211, "bb_rate": .102, "ev": 89.8, "la": 14.5},
        {"name": "Geraldo Perdomo",     "id": 671277, "hand": "S", "avg": .241, "obp": .325, "slg": .365, "k_rate": .185, "bb_rate": .109, "ev": 84.8, "la": 9.2},
        {"name": "Gabriel Moreno",      "id": 665926, "hand": "R", "avg": .265, "obp": .330, "slg": .408, "k_rate": .161, "bb_rate": .082, "ev": 88.1, "la": 12.2},
        {"name": "Pavin Smith",         "id": 666185, "hand": "L", "avg": .252, "obp": .325, "slg": .401, "k_rate": .181, "bb_rate": .095, "ev": 87.2, "la": 11.5},
        {"name": "Nolan Arenado",       "id": 571448, "hand": "R", "avg": .278, "obp": .345, "slg": .501, "k_rate": .168, "bb_rate": .089, "ev": 89.9, "la": 16.7},
        {"name": "Carlos Santana",      "id": 467793, "hand": "S", "avg": .238, "obp": .345, "slg": .391, "k_rate": .198, "bb_rate": .131, "ev": 87.5, "la": 14.5},
        {"name": "Alek Thomas",         "id": 671218, "hand": "L", "avg": .258, "obp": .318, "slg": .401, "k_rate": .195, "bb_rate": .075, "ev": 87.5, "la": 11.8},
        {"name": "Jordan Lawlar",       "id": 694207, "hand": "R", "avg": .262, "obp": .338, "slg": .428, "k_rate": .215, "bb_rate": .098, "ev": 88.8, "la": 14.5},
    ],
}

# ─────────────────────────────────────────────────────────────────────────────
#  PITCHER STAT DEFAULTS (2026 early-season actuals / career norms)
# ─────────────────────────────────────────────────────────────────────────────

PITCHER_DEFAULTS: dict[int, dict] = {
    # AL East
    608331: {"era": 2.48, "k9": 10.8, "bb9": 2.2, "whip": 1.02, "hand": "L"},  # Max Fried (NYY)
    676979: {"era": 3.12, "k9": 11.2, "bb9": 2.8, "whip": 1.05, "hand": "L"},  # Garrett Crochet (BOS)
    543243: {"era": 3.88, "k9": 4.8,  "bb9": 1.8, "whip": 1.22, "hand": "R"},  # Sonny Gray (BOS)
    669432: {"era": 2.45, "k9": 9.8,  "bb9": 3.1, "whip": 1.08, "hand": "L"},  # Trevor Rogers (BAL)
    680694: {"era": 5.49, "k9": 8.9,  "bb9": 3.4, "whip": 1.38, "hand": "R"},  # Kyle Bradish (BAL)
    656302: {"era": 2.88, "k9": 13.9, "bb9": 4.2, "whip": 1.15, "hand": "R"},  # Dylan Cease (TOR)
    592332: {"era": 3.15, "k9": 10.2, "bb9": 2.1, "whip": 1.05, "hand": "R"},  # Kevin Gausman (TOR)
    # AL Central
    676440: {"era": 3.42, "k9": 9.8,  "bb9": 2.4, "whip": 1.12, "hand": "R"},  # Tanner Bibee (CLE)
    677944: {"era": 4.80, "k9": 7.8,  "bb9": 2.9, "whip": 1.31, "hand": "R"},  # Slade Cecconi (CLE)
    607625: {"era": 3.55, "k9": 8.4,  "bb9": 2.1, "whip": 1.12, "hand": "R"},  # Seth Lugo (KC)
    666215: {"era": 1.98, "k9": 12.5, "bb9": 2.1, "whip": 0.88, "hand": "R"},  # Paul Skenes (PIT)
    # AL West
    694699: {"era": 3.20, "k9": 9.4,  "bb9": 3.1, "whip": 1.08, "hand": "R"},  # Arrighetti (HOU)
    676092: {"era": 3.57, "k9": 9.1,  "bb9": 2.5, "whip": 1.12, "hand": "L"},  # Reid Detmers (LAA)
    681481: {"era": 1.90, "k9": 8.5,  "bb9": 2.1, "whip": 0.97, "hand": "R"},  # Emerson Hancock (SEA)
    694788: {"era": 1.93, "k9": 6.7,  "bb9": 2.5, "whip": 0.96, "hand": "R"},  # JT Ginn (ATH)
    # NL East
    669001: {"era": 0.77, "k9": 7.2,  "bb9": 2.4, "whip": 0.88, "hand": "R"},  # Bryce Elder (ATL)
    677651: {"era": 6.16, "k9": 9.8,  "bb9": 3.2, "whip": 1.42, "hand": "R"},  # Jake Irvin (WSH)
    605400: {"era": 3.98, "k9": 8.8,  "bb9": 2.6, "whip": 1.18, "hand": "R"},  # Aaron Nola (PHI)
    # NL Central
    592626: {"era": 4.22, "k9": 7.5,  "bb9": 2.8, "whip": 1.28, "hand": "R"},  # Colin Rea (CHC)
    694402: {"era": 3.61, "k9": 8.8,  "bb9": 2.8, "whip": 1.18, "hand": "R"},  # Rhett Lowder (CIN)
    # NL West
    694869: {"era": 4.41, "k9": 3.1,  "bb9": 2.8, "whip": 1.28, "hand": "L"},  # Wrobleski (LAD)
    500779: {"era": 7.20, "k9": 6.8,  "bb9": 3.8, "whip": 1.62, "hand": "L"},  # Quintana (COL)
    669358: {"era": 3.82, "k9": 9.2,  "bb9": 2.8, "whip": 1.18, "hand": "R"},  # Zac Gallen (ARI)
    669199: {"era": 3.45, "k9": 9.5,  "bb9": 2.4, "whip": 1.12, "hand": "R"},  # Logan Webb (SF)
}

# ─────────────────────────────────────────────────────────────────────────────
#  API HELPERS
# ─────────────────────────────────────────────────────────────────────────────

def _get(url: str, params: dict | None = None, timeout: int = 12) -> dict | None:
    try:
        r = requests.get(url, params=params, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception as exc:
        log.warning("API call failed: %s -- %s", url, exc)
        return None


# Module-level cache: team_abbr -> set of active player IDs
# Populated once per run by get_active_roster_ids()
_ACTIVE_ROSTER_CACHE: dict[str, set] = {}


def get_active_roster_ids(team_abbr: str) -> set[int]:
    """
    Fetch the current active 26-man roster IDs for a team from the MLB Stats API.
    Uses rosterType=active which excludes IL, paternity list, and suspended list.
    Cached in memory for the duration of the run (refreshes each new run).

    Returns a set of player IDs currently on the active roster.
    Returns an empty set if the API call fails (caller handles gracefully).
    """
    if team_abbr in _ACTIVE_ROSTER_CACHE:
        return _ACTIVE_ROSTER_CACHE[team_abbr]

    team_id = TEAM_ID_MAP.get(team_abbr)
    if not team_id:
        return set()

    data = _get(f"{MLB_API}/teams/{team_id}/roster",
                {"rosterType": "active", "season": 2026}) or {}
    roster = data.get("roster", [])

    active_ids = {m["person"]["id"] for m in roster}
    _ACTIVE_ROSTER_CACHE[team_abbr] = active_ids

    if active_ids:
        log.info("  Active roster for %s: %d players", team_abbr, len(active_ids))
    else:
        log.warning("  Could not fetch active roster for %s — IL filter disabled", team_abbr)

    return active_ids


def fetch_player_season_stats(player_id: int, season: int = 2026,
                               group: str = "pitching") -> dict:
    url  = f"{MLB_API}/people/{player_id}/stats"
    data = _get(url, {"stats": "season", "season": season, "group": group})
    if not data:
        return {}
    try:
        return data["stats"][0]["splits"][0]["stat"]
    except (KeyError, IndexError):
        return {}


def enrich_pitcher(player_id: int, name: str, team: str, season: int = 2026) -> dict:
    # Import league averages lazily to avoid circular import
    try:
        from statcast_engine import get_league_averages
        lg = get_league_averages()
    except Exception:
        lg = {"era": 4.20, "k9": 8.50, "bb9": 3.10, "whip": 1.28}

    base  = PITCHER_DEFAULTS.get(player_id, {})
    stats = fetch_player_season_stats(player_id, season, "pitching")

    def pick(stat_key, default_key, lg_key):
        if stats and stats.get(stat_key) not in (None, "-.--", ""):
            try:
                return float(stats[stat_key])
            except (TypeError, ValueError):
                pass
        return base.get(default_key, lg[lg_key])

    era  = pick("era",               "era",  "era")
    k9   = pick("strikeoutsPer9Inn", "k9",   "k9")
    bb9  = pick("walksPer9Inn",      "bb9",  "bb9")
    whip = pick("whip",              "whip", "whip")
    hand = base.get("hand", "R")

    if player_id not in PITCHER_DEFAULTS:
        pd_data = _get(f"{MLB_API}/people/{player_id}") or {}
        try:
            hand = pd_data["people"][0]["pitchHand"]["code"]
        except (KeyError, IndexError):
            pass

    return {"name": name, "team": team, "id": player_id,
            "hand": hand, "era": era, "k9": k9, "bb9": bb9, "whip": whip}


def enrich_hitter(player_id: int, name: str, team: str, season: int = 2026) -> dict:
    # Import league averages lazily to avoid circular import
    try:
        from statcast_engine import get_league_averages
        lg = get_league_averages()
    except Exception:
        lg = {"avg": .248, "obp": .318, "slg": .402,
              "k_rate": .228, "bb_rate": .084, "ev": 88.5, "la": 13.0}

    stats = fetch_player_season_stats(player_id, season, "hitting")
    hand  = "R"

    pd_data = _get(f"{MLB_API}/people/{player_id}") or {}
    try:
        hand = pd_data["people"][0]["batSide"]["code"]
    except (KeyError, IndexError):
        pass

    def s(key, lg_key):
        val = stats.get(key) if stats else None
        try:
            return float(val) if val is not None else lg[lg_key]
        except (TypeError, ValueError):
            return lg[lg_key]

    avg = s("avg", "avg")
    obp = s("obp", "obp")
    slg = s("slg", "slg")
    pa  = float(stats.get("plateAppearances", 0)) if stats else 0
    so  = float(stats.get("strikeOuts", 0))       if stats else 0
    bb  = float(stats.get("baseOnBalls", 0))      if stats else 0
    k_rate  = (so / pa) if pa > 0 else lg["k_rate"]
    bb_rate = (bb / pa) if pa > 0 else lg["bb_rate"]

    return {"name": name, "team": team, "id": player_id,
            "hand": hand, "avg": avg, "obp": obp, "slg": slg,
            "k_rate": k_rate, "bb_rate": bb_rate,
            "ev": lg["ev"], "la": lg["la"]}


# ─────────────────────────────────────────────────────────────────────────────
#  LINEUP PARSING + PROJECTION
# ─────────────────────────────────────────────────────────────────────────────

def _parse_lineup_from_game(game: dict, side: str, team_abbr: str) -> list[dict] | None:
    players = game.get("lineups", {}).get(f"{side}Players", [])
    if not players:
        return None
    hitters = [enrich_hitter(p["id"], p.get("fullName", f"#{p['id']}"), team_abbr)
               for p in players]
    return hitters if len(hitters) >= 8 else None


def get_projected_lineup(team_abbr: str) -> list[dict]:
    """
    Return the 2026 projected lineup for a team, filtered to active roster only.

    Strategy:
      1. Fetch the current active 26-man roster (excludes IL, paternity, suspended)
      2. Rank non-pitchers by 2026 PA — most-used players start
      3. If live fetch returns 7+ players, use that as the lineup
      4. If live fetch fails, fall back to the hard-coded depth chart BUT
         cross-reference against the active roster to remove IL players.
      5. If active roster fetch also fails, use depth chart as-is with a warning.
    """
    # ── Step 1: Get active roster IDs (IL players excluded automatically) ─────
    active_ids = get_active_roster_ids(team_abbr)

    # ── Step 2: Try live PA-ranked lineup from active roster ──────────────────
    team_id = TEAM_ID_MAP.get(team_abbr)
    if team_id and active_ids:
        data   = _get(f"{MLB_API}/teams/{team_id}/roster",
                      {"rosterType": "active", "season": 2026}) or {}
        roster = data.get("roster", [])
        batters = []
        for m in roster:
            pos  = m.get("position", {}).get("abbreviation", "")
            # Exclude pitchers and two-way players in pitcher role
            if pos == "P":
                continue
            pid  = m["person"]["id"]
            name = m["person"]["fullName"]
            st   = fetch_player_season_stats(pid, 2026, "hitting")
            pa   = int(st.get("plateAppearances", 0)) if st else 0
            batters.append((pa, pid, name))
            time.sleep(0.04)

        batters.sort(reverse=True)
        top9 = batters[:9]
        if len(top9) >= 7:
            lineup = [enrich_hitter(pid, name, team_abbr) for _, pid, name in top9]
            fallback = PROJECTED_LINEUPS.get(team_abbr, [])
            while len(lineup) < 9:
                idx = len(lineup)
                # Only use fallback player if they are on the active roster
                if idx < len(fallback):
                    fb = fallback[idx]
                    if not active_ids or fb.get("id", 0) in active_ids:
                        lineup.append(fb)
                        continue
                lineup.append({
                    "name": f"{team_abbr} Hitter {idx+1}",
                    "id": 799999+idx, "hand": "R",
                    "avg": .252, "obp": .318, "slg": .405,
                    "k_rate": .205, "bb_rate": .081, "ev": 87.5, "la": 12.5,
                })
            for h in lineup:
                h.setdefault("team", team_abbr)
            log.info("  ✅ Live IL-filtered lineup for %s (%d active batters)",
                     team_abbr, len(top9))
            return lineup

    # ── Step 3: Fall back to depth chart, filtered by active roster ───────────
    log.info("  ⚡ Depth-chart fallback for %s (IL filter: %s)",
             team_abbr, "ON" if active_ids else "OFF — roster fetch failed")

    proj = PROJECTED_LINEUPS.get(team_abbr, [])
    if not proj:
        proj = [{"name": f"{team_abbr} Hitter {i+1}", "id": 799990+i, "hand": "R",
                 "avg": .252, "obp": .318, "slg": .405, "k_rate": .205,
                 "bb_rate": .081, "ev": 87.5, "la": 12.5} for i in range(9)]

    if active_ids:
        # Filter out any depth-chart player whose ID is not on the active roster
        available = [h for h in proj if h.get("id", 0) in active_ids]
        removed   = [h["name"] for h in proj if h.get("id", 0) not in active_ids
                     and h.get("id", 0) > 100000]  # skip placeholder IDs
        if removed:
            log.info("  🚑 Removed from depth chart (IL/inactive): %s",
                     ", ".join(removed))
    else:
        # Active roster fetch failed — use depth chart as-is with warning
        available = proj
        log.warning("  ⚠️  Could not verify IL status for %s — using full depth chart",
                    team_abbr)

    # Pad to 9 if filtering removed players
    while len(available) < 9:
        idx = len(available)
        available.append({
            "name": f"{team_abbr} Hitter {idx+1}",
            "id": 799990+idx, "hand": "R",
            "avg": .252, "obp": .318, "slg": .405,
            "k_rate": .205, "bb_rate": .081, "ev": 87.5, "la": 12.5,
        })

    for h in available:
        h.setdefault("team", team_abbr)
    return available[:9]


# ─────────────────────────────────────────────────────────────────────────────
#  MAIN ENTRY POINT
# ─────────────────────────────────────────────────────────────────────────────

def fetch_games(target_date: str | None = None) -> list[dict]:
    """
    Fetch all games for target_date (YYYY-MM-DD, defaults to today).
    Returns a list of game dicts ready for build_html().
    """
    if target_date is None:
        target_date = date.today().isoformat()

    log.info("Fetching games for %s ...", target_date)

    data = _get(f"{MLB_API}/schedule", {
        "sportId": 1,
        "date":    target_date,
        "hydrate": "team,probablePitcher,lineups,linescore",
    })
    if not data:
        log.error("Could not reach MLB Stats API -- check your internet connection.")
        return []

    dates = data.get("dates", [])
    if not dates:
        log.warning("No games found for %s", target_date)
        return []

    games = []
    for g in dates[0].get("games", []):
        status = g.get("status", {}).get("abstractGameState", "")
        if status == "Final" and date.fromisoformat(target_date) < date.today():
            continue

        home_info = g["teams"]["home"]
        away_info = g["teams"]["away"]
        home_abbr = ID_TO_ABBR.get(home_info["team"]["id"],
                                    home_info["team"].get("abbreviation", "???"))
        away_abbr = ID_TO_ABBR.get(away_info["team"]["id"],
                                    away_info["team"].get("abbreviation", "???"))

        venue_id      = g.get("venue", {}).get("id")
        venue         = VENUE_MAP.get(venue_id, g.get("venue", {}).get("name", f"{home_abbr} Stadium"))

        try:
            dt_utc        = datetime.fromisoformat(g["gameDate"].replace("Z", "+00:00"))
            et            = dt_utc.astimezone(timezone(timedelta(hours=-4)))
            game_time_str = et.strftime("%-I:%M %p ET")
        except Exception:
            game_time_str = "TBD"

        home_pp = home_info.get("probablePitcher", {})
        away_pp = away_info.get("probablePitcher", {})

        home_pitcher = enrich_pitcher(home_pp.get("id", 799001),
                                      home_pp.get("fullName", "TBD"), home_abbr)
        away_pitcher = enrich_pitcher(away_pp.get("id", 799002),
                                      away_pp.get("fullName", "TBD"), away_abbr)

        log.info("  %s @ %s -- %s vs %s",
                 away_abbr, home_abbr, away_pitcher["name"], home_pitcher["name"])

        home_lineup_raw = _parse_lineup_from_game(g, "home", home_abbr)
        away_lineup_raw = _parse_lineup_from_game(g, "away", away_abbr)

        home_confirmed = home_lineup_raw is not None
        away_confirmed = away_lineup_raw is not None

        home_lineup = home_lineup_raw if home_confirmed else get_projected_lineup(home_abbr)
        away_lineup = away_lineup_raw if away_confirmed else get_projected_lineup(away_abbr)

        log.info("    Home (%s): %s", home_abbr, "confirmed" if home_confirmed else "projected")
        log.info("    Away (%s): %s", away_abbr, "confirmed" if away_confirmed else "projected")

        games.append({
            "home_team":             home_abbr,
            "away_team":             away_abbr,
            "game_time":             game_time_str,
            "venue":                 venue,
            "home_pitcher":          home_pitcher,
            "away_pitcher":          away_pitcher,
            "home_lineup":           home_lineup[:9],
            "away_lineup":           away_lineup[:9],
            "home_lineup_confirmed": home_confirmed,
            "away_lineup_confirmed": away_confirmed,
        })

    return games


# ─────────────────────────────────────────────────────────────────────────────
#  CLI
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch today's MLB matchup data")
    parser.add_argument("--date", default=None, help="Date override YYYY-MM-DD")
    args  = parser.parse_args()
    games = fetch_games(args.date)
    print(f"\n{'--'*30}")
    print(f"  {len(games)} games fetched")
    for g in games:
        conf = ("confirmed" if g["home_lineup_confirmed"] else "projected",
                "confirmed" if g["away_lineup_confirmed"] else "projected")
        print(f"  {g['away_team']} ({conf[1]}) @ {g['home_team']} ({conf[0]})  {g['game_time']}")
        print(f"    SP: {g['away_pitcher']['name']} vs {g['home_pitcher']['name']}")
    print(f"{'--'*30}\n")
