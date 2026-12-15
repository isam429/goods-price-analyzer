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
def fetch_top_deals(store_id: str = "", sort_by: str = "DealRating", page_size: int = 30):
    """Fetches live top PC game deals from CheapShark."""
    params = {
        "sortBy": sort_by,
        "pageSize": page_size,
        "onSale": 1,
    }
    if store_id:
        params["storeID"] = store_id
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
        "best_store": best_row["Store"],
        "best_price": best_price,
        "retail_price": retail_price,
        "advertised_disc": advertised_disc,
        "hist_low": hist_low,
        "hist_date": hist_date,
        "above_low_pct": above_low_pct,
        "verdict": verdict,
        "color": color,
        "deals_df": deals_df,
    }

# --- 3. SIDEBAR NAVIGATION & STORE FILTER ---
st.sidebar.title("🎮 PC Game Deal Tracker")
st.sidebar.caption("Powered by CheapShark Public API (100% Free, No Key Needed)")

try:
    store_map = fetch_stores()
except Exception as e:
    st.error(f"Could not connect to CheapShark API: {e}")
    st.stop()

page = st.sidebar.radio("Go to Page", ["🔍 Game Search & Deal Analyzer", "🏆 Live Top PC Deals Leaderboard"])

st.sidebar.divider()
store_options = {"All PC Stores (Steam, GOG, Epic, etc.)": ""}
for s_id, s_name in sorted(store_map.items(), key=lambda x: x[1]):
    store_options[s_name] = s_id

selected_store_label = st.sidebar.selectbox("Filter Leaderboard by Store", list(store_options.keys()))
selected_store_id = store_options[selected_store_label]

# ==============================================================================
# PAGE 1: GAME SEARCH & REAL VS. SUPPOSED DISCOUNT ANALYZER
# ==============================================================================
if page == "🔍 Game Search & Deal Analyzer":
    st.title("🔍 Steam & PC Game Discount Analyzer")
    st.write("Search any PC game to compare its **advertised store discount** against its **all-time historical low** and competing stores.")

    search_query = st.text_input(
        "Search game title",
        value="Cyberpunk 2077",
        placeholder="Try: Elden Ring, Hades, Witcher 3, Portal 2, Red Dead..."
    )

    if search_query.strip():
        try:
            matches = search_games(search_query)
        except Exception as e:
            st.error(f"Search error: {e}")
            matches = []

        if not matches:
            st.warning("No matching games found on CheapShark. Try a shorter title.")
        else:
            game_choices = {
                f"{m['external']} (Current Best: ${m['cheapest']})": m["gameID"]
                for m in matches
            }
            selected_label = st.selectbox("Select matching game", list(game_choices.keys()))
            selected_game_id = game_choices[selected_label]

            details = fetch_game_details(selected_game_id)
            stats = analyze_game_deals(details, store_map)

            st.divider()
            head_col1, head_col2 = st.columns([1, 4])
            with head_col1:
                if stats["thumb"]:
                    st.image(stats["thumb"], use_container_width=True)
            with head_col2:
                st.subheader(stats["title"])
                st.markdown(f"### Verdict: :{stats['color']}[**{stats['verdict']}**]")
                st.caption(f"Cheapest right now on **{stats['best_store']}** | Historical Low recorded on **{stats['hist_date']}**")

            # Key Discount & Historical Low Metrics
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Best Current Price", f"${stats['best_price']:.2f}", f"On {stats['best_store']}", delta_color="off")
            c2.metric("Regular Retail Price", f"${stats['retail_price']:.2f}")
            c3.metric("Advertised Discount", f"{stats['advertised_disc']:.1f}%")
            c4.metric(
                "All-Time Historical Low",
                f"${stats['hist_low']:.2f}",
                f"{stats['above_low_pct']:+.1f}% vs. all-time low",
                delta_color="inverse"
            )

            col_chart, col_table = st.columns([1.2, 1.3])

            with col_chart:
                fig_prices = go.Figure(data=[
                    go.Bar(
                        name="Regular Retail",
                        x=["Price Comparison"],
                        y=[stats["retail_price"]],
                        marker_color="#ef4444",
                        text=[f"${stats['retail_price']:.2f}"],
                        textposition="auto"
                    ),
                    go.Bar(
                        name="Current Best Deal",
                        x=["Price Comparison"],
                        y=[stats["best_price"]],
                        marker_color="#2563eb",
                        text=[f"${stats['best_price']:.2f}"],
                        textposition="auto"
                    ),
                    go.Bar(
                        name="All-Time Historical Low",
                        x=["Price Comparison"],
                        y=[stats["hist_low"]],
                        marker_color="#10b981",
                        text=[f"${stats['hist_low']:.2f}"],
                        textposition="auto"
                    ),
                ])
                fig_prices.update_layout(
                    title="Retail vs. Current Deal vs. All-Time Low ($)",
                    yaxis_title="Price ($)",
                    barmode="group",
                    template="plotly_white",
                    height=380
                )
                st.plotly_chart(fig_prices, use_container_width=True)

            with col_table:
                st.subheader("Live Prices Across PC Stores")
                display_df = stats["deals_df"][["Store", "Current Price ($)", "Regular Retail ($)", "Advertised Discount (%)"]]
                st.dataframe(display_df, use_container_width=True, hide_index=True)

# ==============================================================================
# PAGE 2: LIVE TOP DEALS LEADERBOARD
# ==============================================================================
elif page == "🏆 Live Top PC Deals Leaderboard":
    st.title("🏆 Live Top PC & Steam Deals")
    st.write("Live discounted games pulled straight from CheapShark, ranked by Deal Rating, Savings %, or Metacritic score.")

    col_sort, col_count = st.columns([2, 1])
    sort_options = {
        "Best Overall Deal Rating": "DealRating",
        "Highest Discount (%)": "Savings",
        "Lowest Price ($)": "Price",
        "Highest Metacritic Score": "Metacritic",
        "Most Recent Deals": "Recent",
    }
    sort_by = sort_options[col_sort.selectbox("Sort Deals By", list(sort_options.keys()))]
    page_size = col_count.slider("Number of deals to load", min_value=10, max_value=60, value=25, step=5)

    try:
        raw_deals = fetch_top_deals(store_id=selected_store_id, sort_by=sort_by, page_size=page_size)
    except Exception as e:
        st.error(f"Error loading deals: {e}")
        raw_deals = []

    if not raw_deals:
        st.warning("No deals returned for this filter.")
    else:
        leaderboard_rows = []
        for d in raw_deals:
            sale_p = float(d.get("salePrice", 0))
            norm_p = float(d.get("normalPrice", 0))
            savings = float(d.get("savings", 0))
            rating = float(d.get("dealRating", 0))
            meta = d.get("metacriticScore", "0")
            store_name = store_map.get(d.get("storeID"), "Unknown")

            leaderboard_rows.append({
                "Game": d.get("title", "Unknown"),
                "Store": store_name,
                "Sale Price ($)": sale_p,
                "Normal Price ($)": norm_p,
                "Discount (%)": round(savings, 1),
                "Deal Rating (0-10)": rating,
                "Metacritic": int(meta) if str(meta).isdigit() and int(meta) > 0 else None,
            })

        lb_df = pd.DataFrame(leaderboard_rows)

        # Highlight top 5 genuine deals vs high-discount low-rated deals
        c_top, c_chart = st.columns([1.3, 1])
        with c_top:
            st.subheader(f"Top {len(lb_df)} Live Deals ({selected_store_label})")
            st.dataframe(lb_df, use_container_width=True, hide_index=True, height=450)

        with c_chart:
            st.subheader("Discount % vs. Deal Quality")
            top_12 = lb_df.head(12)
            fig_lb = px.bar(
                top_12,
                x="Game",
                y="Discount (%)",
                color="Deal Rating (0-10)",
                color_continuous_scale="Viridis",
                hover_data=["Store", "Sale Price ($)", "Normal Price ($)"],
                height=450
            )
            fig_lb.update_layout(xaxis_tickangle=-35, template="plotly_white")
            st.plotly_chart(fig_lb, use_container_width=True)
