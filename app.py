import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import json
import urllib.request
import urllib.parse
import urllib.error
from datetime import datetime, timezone

st.set_page_config(page_title="PC Game Deal & Discount Analyzer", page_icon="🎮", layout="wide")

BASE_URL = "https://www.cheapshark.com/api/1.0"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) PCGameDealTracker/1.0",
    "Accept": "application/json",
}

DEFAULT_STORES = {
    "1": "Steam",
    "2": "GamersGate",
    "3": "GreenManGaming",
    "7": "GOG",
    "8": "Origin / EA",
    "11": "Humble Store",
    "13": "Uplay / Ubisoft",
    "15": "Fanatical",
    "21": "WinGameStore",
    "23": "GameBillet",
    "24": "Voidu",
    "25": "Epic Games Store",
    "27": "Gamesplanet",
    "30": "IndieGala",
    "31": "Blizzard Shop",
    "33": "DLGamer",
    "35": "DreamGame",
}

# --- 1. CHEAPSHARK API HELPER ---
def cheapshark_get(endpoint: str, params: dict = None):
    url = f"{BASE_URL}/{endpoint}"
    if params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8")[:200]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {e.code} ({e.reason}) on {endpoint}. {body}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Network error: {e.reason}")

@st.cache_data(ttl=1800)
def search_deals_by_title(title_query: str):
    """Uses /deals?title=... which is faster and avoids double API calls."""
    return cheapshark_get("deals", {"title": title_query.strip(), "pageSize": 40})

@st.cache_data(ttl=1800)
def fetch_game_history(game_id: str):
    """Fetches historical lowest price for the selected game."""
    return cheapshark_get("games", {"id": str(game_id)})

@st.cache_data(ttl=1800)
def fetch_top_deals(sort_by: str = "DealRating", page_size: int = 25):
    return cheapshark_get("deals", {"sortBy": sort_by, "pageSize": page_size, "onSale": 1})

# --- 2. SIDEBAR NAVIGATION ---
st.sidebar.title("🎮 PC Game Deal Tracker")
st.sidebar.caption("Powered by CheapShark Public API (Free, No Key Needed)")
page = st.sidebar.radio("Go to Page", ["🔍 Game Search & Deal Analyzer", "🏆 Live Top PC Deals Leaderboard"])

# ==============================================================================
# PAGE 1: GAME SEARCH & REAL VS. SUPPOSED DISCOUNT ANALYZER
# ==============================================================================
if page == "🔍 Game Search & Deal Analyzer":
    st.title("🔍 Steam & PC Game Discount Analyzer")
    st.write("Search any PC game to compare its **advertised discount** against **all PC stores** and its **historical low**.")

    with st.form("game_search_form"):
        search_query = st.text_input(
            "Enter game title",
            placeholder="e.g., Portal, Hades, Witcher, Elden Ring, Terraria..."
        )
        submitted = st.form_submit_button("Search Game", type="primary")

    if submitted and search_query.strip():
        try:
            st.session_state["deal_results"] = search_deals_by_title(search_query)
            st.session_state["last_query"] = search_query.strip()
        except Exception as e:
            st.error(f"Search error: {e}")
            st.session_state["deal_results"] = []

    results = st.session_state.get("deal_results", [])

    if "last_query" in st.session_state and not results:
        st.warning(f"No deals found for '{st.session_state['last_query']}'. Try a shorter word like 'Portal' or 'Hades'.")
    elif results:
        # Group deals by gameID so you pick a clean game title
        games_by_id = {}
        for d in results:
            gid = d.get("gameID")
            if gid not in games_by_id:
                games_by_id[gid] = {
                    "title": d.get("title", "Unknown"),
                    "thumb": d.get("thumb", ""),
                    "deals": []
                }
            games_by_id[gid]["deals"].append(d)

        game_options = {
            f"{info['title']} ({len(info['deals'])} store listing{'s' if len(info['deals']) > 1 else ''})": gid
            for gid, info in games_by_id.items()
        }
        selected_label = st.selectbox("Select matching game", list(game_options.keys()))
        selected_gid = game_options[selected_label]
        selected_game = games_by_id[selected_gid]

        # Build store comparison table directly from search results
        rows = []
        for d in selected_game["deals"]:
            sale_p = float(d.get("salePrice", 0))
            norm_p = float(d.get("normalPrice", 0))
            savings = float(d.get("savings", 0))
            store_id = str(d.get("storeID", ""))
            rows.append({
                "Store": DEFAULT_STORES.get(store_id, f"Store #{store_id}"),
                "Current Price ($)": sale_p,
                "Regular Retail ($)": norm_p,
                "Advertised Discount (%)": round(savings, 1),
                "Deal Rating": float(d.get("dealRating", 0)),
            })

        deals_df = pd.DataFrame(rows).sort_values("Current Price ($)")
        best_row = deals_df.iloc[0]
        best_price = float(best_row["Current Price ($)"])
        retail_price = float(best_row["Regular Retail ($)"])
        advertised_disc = float(best_row["Advertised Discount (%)"])

        # Try to fetch all-time historical low (gracefully skipped if rate-limited)
        hist_low = None
        hist_date = "Unknown"
        try:
            hist_data = fetch_game_history(selected_gid)
            cheapest_ever = hist_data.get("cheapestPriceEver", {})
            if cheapest_ever.get("price"):
                hist_low = float(cheapest_ever["price"])
                ts = cheapest_ever.get("date", 0)
                if ts:
                    hist_date = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        except Exception:
            pass

        st.divider()
        head_col1, head_col2 = st.columns([1, 4])
        with head_col1:
            if selected_game["thumb"]:
                st.image(selected_game["thumb"], use_container_width=True)
        with head_col2:
            st.subheader(selected_game["title"])
            if hist_low and hist_low > 0:
                above_low = ((best_price - hist_low) / hist_low) * 100
                if best_price <= hist_low * 1.02:
                    st.markdown("### Verdict: :green[**ALL-TIME LOW (GENUINE DEAL)**]")
                elif advertised_disc >= 50 and above_low <= 20:
                    st.markdown("### Verdict: :green[**STRONG DEAL (NEAR HISTORIC LOW)**]")
                elif advertised_disc >= 20 and above_low > 40:
                    st.markdown("### Verdict: :orange[**FREQUENT SALE / WAIT FOR LOWER**]")
                else:
                    st.markdown("### Verdict: :orange[**MODERATE DISCOUNT**]")
                st.caption(f"Cheapest on **{best_row['Store']}** | Historical Low: **${hist_low:.2f}** on **{hist_date}**")
            else:
                st.markdown(f"### Best Discount: :blue[**{advertised_disc:.1f}% OFF**]")
                st.caption(f"Cheapest right now on **{best_row['Store']}**")

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Best Current Price", f"${best_price:.2f}", f"On {best_row['Store']}", delta_color="off")
        c2.metric("Regular Retail Price", f"${retail_price:.2f}")
        c3.metric("Advertised Discount", f"{advertised_disc:.1f}%")
        if hist_low and hist_low > 0:
            above_low = ((best_price - hist_low) / hist_low) * 100
            c4.metric("All-Time Historical Low", f"${hist_low:.2f}", f"{above_low:+.1f}% vs. all-time low", delta_color="inverse")
        else:
            c4.metric("Best Deal Rating", f"{best_row['Deal Rating']:.1f} / 10")

        col_chart, col_table = st.columns([1.2, 1.3])
        with col_chart:
            bars = [
                go.Bar(name="Regular Retail", x=["Price Comparison"], y=[retail_price], marker_color="#ef4444", text=[f"${retail_price:.2f}"], textposition="auto"),
                go.Bar(name="Current Best Deal", x=["Price Comparison"], y=[best_price], marker_color="#2563eb", text=[f"${best_price:.2f}"], textposition="auto"),
            ]
            if hist_low and hist_low > 0:
                bars.append(go.Bar(name="All-Time Historical Low", x=["Price Comparison"], y=[hist_low], marker_color="#10b981", text=[f"${hist_low:.2f}"], textposition="auto"))
            fig_prices = go.Figure(data=bars)
            fig_prices.update_layout(title="Price Comparison ($)", yaxis_title="Price ($)", barmode="group", template="plotly_white", height=380)
            st.plotly_chart(fig_prices, use_container_width=True)

        with col_table:
            st.subheader("Live Prices Across PC Stores")
            st.dataframe(deals_df, use_container_width=True, hide_index=True)

# ==============================================================================
# PAGE 2: LIVE TOP DEALS LEADERBOARD
# ==============================================================================
elif page == "🏆 Live Top PC Deals Leaderboard":
    st.title("🏆 Live Top PC & Steam Deals")
    st.write("Live discounted games pulled straight from CheapShark.")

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
        raw_deals = fetch_top_deals(sort_by=sort_by, page_size=page_size)
    except Exception as e:
        st.error(f"Error loading deals: {e}")
        raw_deals = []

    if raw_deals:
        leaderboard_rows = []
        for d in raw_deals:
            sale_p = float(d.get("salePrice", 0))
            norm_p = float(d.get("normalPrice", 0))
            savings = float(d.get("savings", 0))
            rating = float(d.get("dealRating", 0))
            meta = d.get("metacriticScore", "0")
            store_id = str(d.get("storeID", ""))

            leaderboard_rows.append({
                "Game": d.get("title", "Unknown"),
                "Store": DEFAULT_STORES.get(store_id, f"Store #{store_id}"),
                "Sale Price ($)": sale_p,
                "Normal Price ($)": norm_p,
                "Discount (%)": round(savings, 1),
                "Deal Rating (0-10)": rating,
                "Metacritic": int(meta) if str(meta).isdigit() and int(meta) > 0 else None,
            })

        lb_df = pd.DataFrame(leaderboard_rows)

        c_top, c_chart = st.columns([1.3, 1])
        with c_top:
            st.subheader(f"Top {len(lb_df)} Live Deals")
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
