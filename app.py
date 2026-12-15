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
        reasons.append(("Sale Calendar", f"{sale_name} starts in {days_to_sale} day(s) — high odds of an imminent price drop.", +20))
    elif days_to_sale <= 35:
        score += 10
        reasons.append(("Sale Calendar", f"{sale_name} is {days_to_sale} days away.", +10))
    else:
        score -= 5
        reasons.append(("Sale Calendar", f"Next major seasonal sale ({sale_name}) is {days_to_sale} days away.", -5))

    sale_probability = max(5, min(98, score))

    # Estimate expected typical sale discount based on age & publisher
    if any(r in pub_text for r in RARE_DISCOUNTERS):
        expected_discount = 0
    elif age_days < 60:
        expected_discount = 10
    elif age_days < 270:
        expected_discount = 25
    elif age_days < 730:
        expected_discount = 50
    else:
        expected_discount = 65

    expected_sale_price = round(initial_price * (1 - expected_discount / 100.0), 2)
    potential_savings = round(max(final_price - expected_sale_price, 0.0), 2)

    # --- Final Purchase Recommendation ---
    if current_discount > 0 and current_discount >= expected_discount - 5:
        verdict = "BUY NOW — STRONG DISCOUNT ACTIVE"
        color = "green"
        summary = f"Currently {current_discount}% off, which matches or beats its expected {expected_discount}% sale range."
    elif current_discount > 0 and is_sale_active:
        verdict = "BUY NOW — SEASONAL SALE PRICE"
        color = "green"
        summary = f"{sale_name} is active and the game is {current_discount}% off."
    elif current_discount > 0 and days_to_sale <= 14:
        verdict = "CONSIDER WAITING — MAJOR SALE IMMINENT"
        color = "orange"
        summary = f"Currently {current_discount}% off, but {sale_name} starts in {days_to_sale} day(s) and could bring a deeper cut (~{expected_discount}%)."
    elif current_discount > 0:
        verdict = "GOOD TO BUY — CURRENTLY ON SALE"
        color = "green"
        summary = f"Currently discounted by {current_discount}% (saving {initial_price - final_price:.2f})."
    else:
        # Currently at 0% discount (full price)
        if sale_probability >= 65 and expected_discount >= 20:
            verdict = "WAIT — HIGH CHANCE OF UPCOMING SALE"
            color = "red"
            summary = f"Currently full price, but this title frequently goes on sale (~{expected_discount}% off). Waiting until {sale_name} ({days_to_sale} days) could save ~{potential_savings:.2f}."
        elif sale_probability >= 45 and days_to_sale <= 21:
            verdict = "WAIT — SEASONAL SALE WITHIN 3 WEEKS"
            color = "orange"
            summary = f"{sale_name} begins in {days_to_sale} day(s). Hold off unless you want to play immediately."
        else:
            verdict = "SAFE TO BUY AT FULL PRICE"
            color = "blue"
            summary = "Low likelihood of a deep discount soon (either a brand-new release or a publisher that rarely discounts)."

    return {
        "verdict": verdict,
        "color": color,
        "summary": summary,
        "sale_probability": sale_probability,
        "current_discount": current_discount,
        "expected_discount": expected_discount,
        "initial_price": initial_price,
        "final_price": final_price,
        "expected_sale_price": expected_sale_price,
        "potential_savings": potential_savings,
        "sale_name": sale_name,
        "days_to_sale": days_to_sale,
        "is_sale_active": is_sale_active,
        "age_days": age_days,
        "reasons": reasons,
    }

# --- 3. SIDEBAR NAVIGATION ---
st.sidebar.title("🎮 Steam Deal & Predictor")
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

page = st.sidebar.radio(
    "Go to Page",
    [
        "🔮 Buy vs. Wait Sale Predictor",
        "🔍 Steam Game Search & Analyzer",
        "🏆 Live Steam Specials Leaderboard",
    ]
)

if "searched_games" not in st.session_state:
    st.session_state["searched_games"] = {}

# ==============================================================================
# PAGE 1: PREDICTIVE "BUY VS. WAIT" SALE ALGORITHM
# ==============================================================================
if page == "🔮 Buy vs. Wait Sale Predictor":
    st.title("🔮 Predictive Steam 'Buy vs. Wait' Algorithm")
    st.write("Evaluates whether you should buy a game today or wait for a discount using **game age**, **publisher sale cadence**, **current discount depth**, and **Steam's seasonal sale calendar**.")

    with st.form("predict_search_form"):
        pred_query = st.text_input(
            "Enter Steam game to analyze",
            placeholder="e.g., Elden Ring, Cyberpunk 2077, Factorio, Hades, Red Dead Redemption 2..."
        )
        pred_submitted = st.form_submit_button("Run Purchase Prediction", type="primary")

    if pred_submitted and pred_query.strip():
        try:
            st.session_state["pred_matches"] = search_steam_games(pred_query, cc=country_code)
            st.session_state["last_pred_query"] = pred_query.strip()
        except Exception as e:
            st.error(f"Search failed: {e}")
            st.session_state["pred_matches"] = []

    pred_matches = st.session_state.get("pred_matches", [])

    if "last_pred_query" in st.session_state and not pred_matches:
        st.warning(f"No games found on Steam for '{st.session_state['last_pred_query']}'.")
    elif pred_matches:
        choices = {f"{m.get('name', 'Unknown')} (AppID: {m.get('id')})": m.get("id") for m in pred_matches}
        selected_label = st.selectbox("Select game to predict", list(choices.keys()))
        selected_appid = choices[selected_label]

        try:
            details = fetch_steam_app_details(selected_appid, cc=country_code)
            name = details.get("name", "Unknown")
            header_img = details.get("header_image", "")
            is_free = details.get("is_free", False)
            price_ov = details.get("price_overview")

            st.divider()
            col_img, col_head = st.columns([1.2, 2.8])
            with col_img:
                if header_img:
                    st.image(header_img, use_container_width=True)
            with col_head:
                st.subheader(name)
                pubs = ", ".join(details.get("publishers", [])) or "Unknown Publisher"
                rel = details.get("release_date", {}).get("date", "Unknown")
                st.caption(f"Publisher: **{pubs}** | Release Date: **{rel}**")

            if is_free or not price_ov:
                st.info("This game is **Free to Play** (or has no paid store listing) — no need to wait for a sale!")
            else:
                pred = predict_purchase_decision(details)

                st.markdown(f"## Recommendation: :{pred['color']}[**{pred['verdict']}**]")
                st.write(pred["summary"])

                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Current Price", f"{currency_symbol}{pred['final_price']:.2f}", f"-{pred['current_discount']}% off" if pred["current_discount"] > 0 else "Full Price")
                m2.metric("Frequent Sale Score", f"{pred['sale_probability']}%", "Likelihood of regular sales")
                m3.metric("Expected Sale Price", f"{currency_symbol}{pred['expected_sale_price']:.2f}", f"~{pred['expected_discount']}% typical off")
                if pred["is_sale_active"]:
                    m4.metric("Seasonal Sale Status", "ACTIVE NOW", pred["sale_name"])
                else:
                    m4.metric("Next Major Sale", f"In {pred['days_to_sale']} days", pred["sale_name"])

                col_gauge, col_factors = st.columns([1, 1.4])

                with col_gauge:
                    fig_gauge = go.Figure(go.Indicator(
                        mode="gauge+number",
                        value=pred["sale_probability"],
                        number={"suffix": "%"},
                        title={"text": "Sale Frequency Probability"},
                        gauge={
                            "axis": {"range": [0, 100]},
                            "bar": {"color": "#2563eb"},
                            "steps": [
                                {"range": [0, 35], "color": "#fee2e2"},
                                {"range": [35, 65], "color": "#fef3c7"},
                                {"range": [65, 100], "color": "#dcfce7"},
                            ],
                        },
                    ))
                    fig_gauge.update_layout(height=320, margin=dict(t=50, b=10, l=20, r=20))
                    st.plotly_chart(fig_gauge, use_container_width=True)

                with col_factors:
                    st.subheader("How the Algorithm Scored This Game")
                    factor_df = pd.DataFrame([
                        {
                            "Signal": f_name,
                            "Impact": f"{impact:+d} pts",
                            "Explanation": desc,
                        }
                        for f_name, desc, impact in pred["reasons"]
                    ])
                    st.dataframe(factor_df, use_container_width=True, hide_index=True)

                    # Price comparison bar
                    fig_bar = go.Figure(data=[
                        go.Bar(name="Current Price", x=["Price"], y=[pred["final_price"]], marker_color="#2563eb", text=[f"{currency_symbol}{pred['final_price']:.2f}"], textposition="auto"),
                        go.Bar(name="Predicted Sale Price", x=["Price"], y=[pred["expected_sale_price"]], marker_color="#10b981", text=[f"{currency_symbol}{pred['expected_sale_price']:.2f}"], textposition="auto"),
                    ])
                    fig_bar.update_layout(title="Current Price vs. Predicted Sale Price", barmode="group", template="plotly_white", height=230, margin=dict(t=40, b=10))
                    st.plotly_chart(fig_bar, use_container_width=True)

        except Exception as e:
            st.error(f"Prediction error: {e}")

# ==============================================================================
# PAGE 2: STEAM GAME SEARCH & DISCOUNT ANALYZER
# ==============================================================================
elif page == "🔍 Steam Game Search & Analyzer":
    st.title("🔍 Steam Store Game & Discount Analyzer")
    st.write("Search any game on Steam to inspect its **live price**, **regular retail price**, and **discount percentage**.")

    with st.form("steam_search_form"):
        search_term = st.text_input(
            "Enter Steam game name",
            placeholder="e.g., Portal 2, Cyberpunk 2077, Elden Ring, Hades..."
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
                st.info("This title is either **Free to Play** or does not have a purchasable price listed right now.")
            else:
                initial_price = price_ov.get("initial", 0) / 100.0
                final_price = price_ov.get("final", 0) / 100.0
                discount_pct = int(price_ov.get("discount_percent", 0))
                savings_amt = max(initial_price - final_price, 0.0)

                st.session_state["searched_games"][selected_appid] = {
                    "Game": name,
                    "Source": "Your Search",
                    "Current Price": final_price,
                    "Regular Price": initial_price,
                    "Discount (%)": discount_pct,
                    "You Save": round(savings_amt, 2),
                }

                c1, c2, c3, c4 = st.columns(4)
                c1.metric("Current Steam Price", f"{currency_symbol}{final_price:.2f}")
                c2.metric("Regular Retail Price", f"{currency_symbol}{initial_price:.2f}")
                c3.metric("Official Discount", f"{discount_pct}%", f"Save {currency_symbol}{savings_amt:.2f}")
                c4.metric("Metacritic Score", f"{metacritic} / 100" if metacritic else "N/A")

                fig = go.Figure(data=[
                    go.Bar(name="Regular Retail Price", x=["Steam Store Pricing"], y=[initial_price], marker_color="#ef4444", text=[f"{currency_symbol}{initial_price:.2f}"], textposition="auto"),
                    go.Bar(name="Current Sale Price", x=["Steam Store Pricing"], y=[final_price], marker_color="#10b981" if discount_pct > 0 else "#2563eb", text=[f"{currency_symbol}{final_price:.2f}"], textposition="auto"),
                ])
                fig.update_layout(title=f"Regular vs. Current Steam Price ({currency_symbol})", yaxis_title=f"Price ({currency_symbol})", barmode="group", template="plotly_white", height=360)
                st.plotly_chart(fig, use_container_width=True)

        except Exception as e:
            st.error(f"Could not fetch game details from Steam: {e}")

# ==============================================================================
# PAGE 3: LIVE STEAM SPECIALS LEADERBOARD
# ==============================================================================
elif page == "🏆 Live Steam Specials Leaderboard":
    st.title("🏆 Live Steam Front-Page Specials")
    st.write("Real-time discounted games pulled directly from Steam's featured specials feed, plus any games you searched.")

    try:
        specials = fetch_steam_specials(cc=country_code)
    except Exception as e:
        st.error(f"Could not load Steam specials: {e}")
        specials = []

    rows = []
    seen_ids = set()

    for appid, item in st.session_state["searched_games"].items():
        rows.append(item)
        seen_ids.add(appid)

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
