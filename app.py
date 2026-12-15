import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import json
import re
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime, date

st.set_page_config(page_title="Steam Sale Predictor & Deal Analyzer", page_icon="🎮", layout="wide")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SteamSalePredictor/1.0",
    "Accept": "application/json",
}

# Known publisher discount tendencies on Steam
FREQUENT_DISCOUNTERS = {
    "ubisoft", "electronic arts", "capcom", "bandai namco", "sega", "square enix",
    "warner bros", "2k", "bethesda", "cd projekt", "devolver digital", "focus entertainment",
    "thq nordic", "paradox interactive", "team17", "505 games", "kojima productions",
    "playstation pc", "xbox game studios", "deep silver", "techland", "io interactive"
}

RARE_DISCOUNTERS = {
    "wube software", "ludeon studios", "nintendo", "battlestate"
}

# Upcoming major Steam seasonal sale windows
STEAM_SEASONAL_SALES = [
    ("Steam Winter Sale", date(2026, 12, 17), date(2027, 1, 4)),
    ("Steam Spring Sale", date(2027, 3, 18), date(2027, 3, 25)),
    ("Steam Summer Sale", date(2027, 6, 24), date(2027, 7, 8)),
    ("Steam Autumn Sale", date(2027, 9, 30), date(2027, 10, 7)),
    ("Steam Winter Sale", date(2027, 12, 16), date(2028, 1, 4)),
]

# --- 1. STEAM STORE API HELPERS ---
def steam_get(url: str, params: dict = None):
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"Steam HTTP {e.code}: {e.reason}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Network error connecting to Steam: {e.reason}")

@st.cache_data(ttl=900)
def search_steam_games(term: str, cc: str = "US"):
    data = steam_get(
        "https://store.steampowered.com/api/storesearch/",
        {"term": term.strip(), "l": "english", "cc": cc},
    )
    return data.get("items", [])

@st.cache_data(ttl=900)
def fetch_steam_app_details(appid: int, cc: str = "US"):
    data = steam_get(
        "https://store.steampowered.com/api/appdetails",
        {"appids": str(appid), "cc": cc, "l": "english"},
    )
    app_entry = data.get(str(appid), {})
    if not app_entry.get("success"):
        raise ValueError("Steam did not return details for this App ID.")
    return app_entry.get("data", {})

@st.cache_data(ttl=900)
def fetch_steam_specials(cc: str = "US"):
    data = steam_get(
        "https://store.steampowered.com/api/featuredcategories/",
        {"cc": cc, "l": "english"},
    )
    return data.get("specials", {}).get("items", [])

# --- 2. PREDICTIVE SALE & PURCHASE ENGINE ---
def get_next_steam_sale(today: date = None):
    today = today or date.today()
    for name, start_d, end_d in STEAM_SEASONAL_SALES:
        if start_d <= today <= end_d:
            return name, 0, True, (end_d - today).days
        if today < start_d:
            return name, (start_d - today).days, False, (end_d - start_d).days
    return "Next Seasonal Sale", 45, False, 7

def parse_steam_release_date(release_obj: dict):
    if not release_obj or release_obj.get("coming_soon"):
        return None
    raw = release_obj.get("date", "").strip()
    for fmt in ("%b %d, %Y", "%d %b, %Y", "%B %d, %Y", "%b %Y", "%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    year_match = re.search(r"(20\d{2}|19\d{2})", raw)
    if year_match:
        return date(int(year_match.group(1)), 6, 15)
    return None

def predict_purchase_decision(details: dict):
    today = date.today()
    price_ov = details.get("price_overview") or {}
    initial_price = price_ov.get("initial", 0) / 100.0
    final_price = price_ov.get("final", 0) / 100.0
    current_discount = int(price_ov.get("discount_percent", 0))

    publishers = [p.lower() for p in details.get("publishers", [])]
    developers = [d.lower() for d in details.get("developers", [])]
    genres = [g["description"] for g in details.get("genres", [])]
    is_indie = "Indie" in genres
    release_dt = parse_steam_release_date(details.get("release_date", {}))
    age_days = (today - release_dt).days if release_dt else 365

    sale_name, days_to_sale, is_sale_active, sale_days_left = get_next_steam_sale(today)

    # --- Calculate Sale Frequency / Discount Probability Score (0 - 100) ---
    score = 50
    reasons = []

    # Factor 1: Game Age & Steam 30-day Cooldown Rule
    if age_days < 30:
        score -= 35
        reasons.append(("Release Age", f"Released {age_days} days ago (within Steam's 30-day launch discount cooldown).", -35))
    elif age_days < 120:
        score -= 10
        reasons.append(("Release Age", f"Recent release ({age_days} days old) — typically sees shallow 10%–20% introductory discounts.", -10))
    elif age_days < 365:
        score += 12
        reasons.append(("Release Age", f"{age_days} days old — past launch window and eligible for regular seasonal discounts.", +12))
    else:
        years = round(age_days / 365, 1)
        score += 22
        reasons.append(("Release Age", f"Catalog title ({years} years old) — mature games regularly enter deep seasonal sales.", +22))

    # Factor 2: Publisher & Genre Discount Behavior
    pub_text = " ".join(publishers + developers)
    if any(r in pub_text for r in RARE_DISCOUNTERS):
        score -= 40
        reasons.append(("Publisher Policy", "Publisher has a known policy of rarely or never discounting this title.", -40))
    elif any(f in pub_text for f in FREQUENT_DISCOUNTERS):
        score += 20
        reasons.append(("Publisher Cadence", "Major publisher with a consistent history of discounting in almost every Steam seasonal event.", +20))
    elif is_indie:
        score += 10
        reasons.append(("Genre / Studio", "Indie titles frequently participate in both seasonal sales and Steam genre Fests.", +10))
    else:
        score += 5
        reasons.append(("Publisher Cadence", "Standard Steam catalog title — typically participates in major seasonal sales.", +5))

    # Factor 3: Proximity to Next Major Steam Sale
    if is_sale_active:
        score += 15
        reasons.append(("Sale Calendar", f"{sale_name} is LIVE right now ({sale_days_left} days left).", +15))
    elif days_to_sale <= 14:
        score += 20
        reasons.append(("Sale Calendar", f"{sale_name} starts in {days_to_sale} day(s)
