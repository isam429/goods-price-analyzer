import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import json
import urllib.request
import urllib.parse
from datetime import datetime

st.set_page_config(page_title="PC Game Deal & Discount Analyzer", page_icon="🎮", layout="wide")

BASE_URL = "https://www.cheapshark.com/api/1.0"
HEADERS = {"User-Agent": "PCGameDealAnalyzer/1.0 (StreamlitApp)"}

# --- 1. CHEAPSHARK API HELPERS (BUILT-IN PYTHON ONLY, NO API KEY NEEDED) ---
def cheapshark_get(endpoint: str, params: dict = None):
    url = f"{BASE_URL}/{endpoint}"
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))

@st.cache_data(ttl=3600)
def fetch_stores():
    """Maps CheapShark storeID -> Store Name (e.g., '1' -> 'Steam')."""
    stores = cheapshark_get("stores")
    return {s["storeID"]: s["storeName"] for s in stores if s.get("isActive", 1)}

@st.cache_data(ttl=600)
def search_games(title_query: str):
    """Searches CheapShark for matching games by title."""
    return cheapshark_get("games", {"title": title_query.strip(), "limit": 20})

@st.cache_data(ttl=600)
def fetch_game_details(game_id: str):
    """Fetches full cross-store prices and historical low for a CheapShark gameID."""
    return cheapshark_get("games", {"id": str(game_id)})

@st.cache_data(ttl=600)
def fetch_top_deals(sort_by: str = "DealRating", page_size: int = 30):
    """Fetches live top PC game deals from CheapShark across all stores."""
    params = {
        "sortBy": sort_by,
        "pageSize": page_size,
        "onSale": 1,
    }
    return cheapshark_get("deals", params)

# --- 2. METRIC & VERDICT CALCULATOR ---
def analyze_game_deals(game_data: dict, store_map: dict):
    info = game_data.get("info", {})
    cheapest_ever = game_data.get("cheapestPriceEver", {})
    deals = game_data.get("deals", [])

    title = info.get("title", "Unknown Game")
    thumb = info.get("thumb", "")
    hist_low = float(cheapest_ever.get("price", 0) or 0)
    hist_date_ts = cheapest_ever.get("date", 0)
    hist_date = datetime.utcfromtimestamp(hist_date_ts).strftime("%Y-%m-%d") if hist_date_ts else "Unknown"

    rows = []
    for d in deals:
        sale_p = float(d.get("price", 0))
        retail_p = float(d.get("retailPrice", 0))
        savings = float(d.get("savings", 0))
        store_name = store_map.get(d.get("storeID"), f"Store #{d.get('storeID')}")
        rows.append({
            "Store": store_name,
            "Current Price ($)": sale_p,
            "Regular Retail ($)": retail_p,
            "Advertised Discount (%)": round(savings, 1),
            "Deal ID": d.get("dealID", "")
        })

    deals_df = pd.DataFrame(rows).sort_values("Current Price ($)")
    best_row = deals_df.iloc[0]

    best_price = float(best_row["Current Price ($)"])
    retail_price = float(best_row["Regular Retail ($)"])
    advertised_disc = float(best_row["Advertised Discount (%)"])

    # How close is the current best price to the all-time historical low?
    above_low_pct = ((best_price - hist_low) / hist_low * 100) if hist_low > 0 else 0.0

    # Verdict logic comparing advertised % off vs. historical low reality
    if hist_low > 0 and best_price <= hist_low * 1.02:
        verdict = "ALL-TIME LOW (GENUINE DEAL)"
        color = "green"
    elif advertised_disc >= 50 and above_low_pct <= 20:
        verdict = "STRONG DEAL (NEAR HISTORIC LOW)"
        color = "green"
    elif advertised_disc >= 20 and above_low_pct > 40:
        verdict = "FREQUENT SALE / WAIT FOR LOWER"
        color = "orange"
    elif advertised_disc == 0:
        verdict = "FULL RETAIL PRICE"
        color = "red"
    else:
        verdict = "MODERATE DISCOUNT"
        color = "orange"

    return {
        "title": title,
        "thumb": thumb,
