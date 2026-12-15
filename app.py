import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import json
import urllib.request
import urllib.parse
import urllib.error

st.set_page_config(page_title="Steam Store Deal & Discount Analyzer", page_icon="🎮", layout="wide")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) SteamDealAnalyzer/1.0",
    "Accept": "application/json",
}

# --- 1. STEAM STORE API HELPERS (100% BUILT-IN PYTHON, NO API KEY NEEDED) ---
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
    """Searches Steam's live store catalog by keyword."""
    data = steam_get(
        "https://store.steampowered.com/api/storesearch/",
        {"term": term.strip(), "l": "english", "cc": cc},
    )
    return data.get("items", [])

@st.cache_data(ttl=900)
def fetch_steam_app_details(appid: int, cc: str = "US"):
    """Fetches detailed price_overview, header image, genres, and Metacritic score."""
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
    """Fetches Steam's live front-page specials and top sellers."""
    data = steam_get(
        "https://store.steampowered.com/api/featuredcategories/",
        {"cc": cc, "l": "english"},
    )
    specials = data.get("specials", {}).get("items", [])
    top_sellers = data.get("top_sellers", {}).get("items", [])
    return specials, top_sellers

# --- 2. SIDEBAR CONFIGURATION ---
st.sidebar.title("🎮 Steam Deal Analyzer")
st.sidebar.caption("Connected to Steam Official Store API (Free, No Key Needed)")

region_map = {
    "United States (USD)": ("US", "$"),
    "United Kingdom (GBP)": ("GB", "£"),
    "European Union (EUR)": ("DE", "€"),
    "Canada (CAD)": ("CA", "CA$"),
    "Australia (AUD)": ("AU", "A$"),
}
region_label = st.sidebar.selectbox("Steam Store Region", list(region_map.keys()))
country_code, currency_symbol = region_map[region_label]

page = st.sidebar.radio("Go to Page", ["🔍 Steam Game Search & Analyzer", "🏆 Live Steam Specials Leaderboard"])

if "searched_games" not in st.session_state:
    st.session_state["searched_games"] = {}

# ==============================================================================
# PAGE 1: STEAM GAME SEARCH & DISCOUNT ANALYZER
# ==============================================================================
if page == "🔍 Steam Game Search & Analyzer":
    st.title("🔍 Steam Store Game & Discount Analyzer")
    st.write("Search any game on Steam to inspect its **live price**, **regular retail price**, **discount percentage**, and **savings**.")

    with st.form("steam_search_form"):
        search_term = st.text_input(
            "Enter Steam game name",
            placeholder="e.g., Portal 2, Cyberpunk 2077, Elden Ring, Hades, Stardew Valley..."
        )
        submitted = st.form_submit_button("Search Steam Store", type="primary")

    if submitted and search_term.strip():
        try:
            st.session_state["steam_matches"] = search_steam_games(search_term, cc=country_code)
            st.session_state["last_steam_query"] = search_term.strip()
        except Exception as e:
            st.error(f"Search failed: {e}")
            st.session_state["steam_matches"] = []

    matches = st.session_state.get("steam_matches", [])

    if "last_steam_query" in st.session_state and not matches:
        st.warning(f"No games found on Steam for '{st.session_state['last_steam_query']}'.")
    elif matches:
        choices = {}
        for item in matches:
            appid = item.get("id")
            name = item.get("name", "Unknown")
            price_info = item.get("price")
            if price_info:
                final_p = price_info.get("final", 0) / 100.0
                disc = price_info.get("discount_percent", 0)
                tag = f"{currency_symbol}{final_p:.2f} (-{disc}%)" if disc > 0 else f"{currency_symbol}{final_p:.2f}"
            else:
                tag = "Free / Unlisted"
            choices[f"{name} — [{tag}]"] = appid

        selected_label = st.selectbox("Select matching Steam title", list(choices.keys()))
        selected_appid = choices[selected_label]

        try:
            details = fetch_steam_app_details(selected_appid, cc=country_code)
            name = details.get("name", "Unknown Game")
            header_img = details.get("header_image", "")
            short_desc = details.get("short_description", "")
            is_free = details.get("is_free", False)
            metacritic = details.get("metacritic", {}).get("score")
            genres = ", ".join([g["description"] for g in details.get("genres", [])]) or "Game"
            price_ov = details.get("price_overview")

            st.divider()
            col_img, col_info = st.columns([1.3, 2.7])
            with col_img:
                if header_img:
                    st.image(header_img, use_container_width=True)
            with col_info:
                st.subheader(name)
                st.caption(f"App ID: `{selected_appid}` | Genres: {genres}")
                if short_desc:
                    st.write(short_desc)

            if is_free or not price_ov:
                st.info("This title is either **Free to Play** or does not have a purchasable price listed on Steam right now.")
            else:
                initial_price = price_ov.get("initial", 0) / 100.0
                final_price = price_ov.get("final", 0) / 100.0
                discount_pct = int(price_ov.get("discount_percent", 0))
                savings_amt = max(initial_price - final_price, 0.0)

                # Save to session history so it also shows up on the leaderboard tab
                st.session_state["searched_games"][selected_appid] = {
                    "Game": name,
                    "Source": "Your Search",
                    "Current Price": final_price,
                    "Regular Price": initial_price,
                    "Discount (%)": discount_pct,
                    "You Save": round(savings_amt, 2),
                }

                if discount_pct >= 50:
                    st.markdown(f"### Verdict: :green[**DEEP STEAM DISCOUNT ({discount_pct}% OFF)**]")
                elif discount_pct > 0:
                    st.markdown(f"### Verdict: :orange[**ACTIVE STEAM SALE ({discount_pct}% OFF)**]")
                else:
                    st.markdown("### Verdict: :red[**FULL RETAIL PRICE (0% OFF)**]")

                c1, c2, c3, c4 = st.columns(4)
                c1.metric("Current Steam Price", f"{currency_symbol}{final_price:.2f}")
                c2.metric("Regular Retail Price", f"{currency_symbol}{initial_price:.2f}")
                c3.metric("Official Discount", f"{discount_pct}%", f"Save {currency_symbol}{savings_amt:.2f}")
                c4.metric("Metacritic Score", f"{metacritic} / 100" if metacritic else "N/A")

                # Visual Price Breakdown Chart
                fig = go.Figure(data=[
                    go.Bar(
                        name="Regular Retail Price",
                        x=["Steam Store Pricing"],
                        y=[initial_price],
                        marker_color="#ef4444",
                        text=[f"{currency_symbol}{initial_price:.2f}"],
                        textposition="auto",
                    ),
                    go.Bar(
                        name="Current Sale Price",
                        x=["Steam Store Pricing"],
                        y=[final_price],
                        marker_color="#10b981" if discount_pct > 0 else "#2563eb",
                        text=[f"{currency_symbol}{final_price:.2f}"],
                        textposition="auto",
                    ),
                ])
                fig.update_layout(
                    title=f"Regular vs. Current Steam Price ({currency_symbol})",
                    yaxis_title=f"Price ({currency_symbol})",
                    barmode="group",
                    template="plotly_white",
                    height=360,
                )
                st.plotly_chart(fig, use_container_width=True)

        except Exception as e:
            st.error(f"Could not fetch game details from Steam: {e}")

# ==============================================================================
# PAGE 2: LIVE STEAM SPECIALS LEADERBOARD
# ==============================================================================
elif page == "🏆 Live Steam Specials Leaderboard":
    st.title("🏆 Live Steam Front-Page Specials")
    st.write("Real-time discounted games pulled directly from Steam's featured specials feed, plus any games you searched.")

    try:
        specials, top_sellers = fetch_steam_specials(cc=country_code)
    except Exception as e:
        st.error(f"Could not load Steam specials: {e}")
        specials, top_sellers = [], []

    rows = []
    seen_ids = set()

    # Include games searched during this session first
    for appid, item in st.session_state["searched_games"].items():
        rows.append(item)
        seen_ids.add(appid)

    # Add live Steam front-page specials
    for s in specials:
        appid = s.get("id")
        if appid in seen_ids:
            continue
        seen_ids.add(appid)
        orig_p = s.get("original_price", 0) / 100.0
        final_p = s.get("final_price", 0) / 100.0
        disc = int(s.get("discount_percent", 0))
        rows.append({
            "Game": s.get("name", "Unknown"),
            "Source": "Steam Featured Special",
            "Current Price": final_p,
            "Regular Price": orig_p,
            "Discount (%)": disc,
            "You Save": round(max(orig_p - final_p, 0.0), 2),
        })

    if not rows:
        st.warning("No specials returned from Steam right now.")
    else:
        lb_df = pd.DataFrame(rows).sort_values("Discount (%)", ascending=False)

        col_table, col_chart = st.columns([1.3, 1])
        with col_table:
            st.subheader(f"Live Steam Deals ({len(lb_df)} Games)")
            st.dataframe(lb_df, use_container_width=True, hide_index=True, height=450)

        with col_chart:
            st.subheader("Top Discounts (%)")
            fig_lb = px.bar(
                lb_df.head(12),
                x="Game",
                y="Discount (%)",
                color="You Save",
                color_continuous_scale="Tealgrn",
                hover_data=["Current Price", "Regular Price", "Source"],
                height=450,
            )
            fig_lb.update_layout(xaxis_tickangle=-35, template="plotly_white")
            st.plotly_chart(fig_lb, use_container_width=True)
