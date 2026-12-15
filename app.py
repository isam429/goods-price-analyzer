import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import numpy as np
import re
import json
import gzip
import urllib.request
import urllib.parse

st.set_page_config(page_title="Amazon Deal & Fake Discount Analyzer", page_icon="🏷️", layout="wide")

# --- 1. KEEPA API FETCHER (USES ONLY BUILT-IN PYTHON LIBRARIES) ---
def parse_keepa_csv_series(raw_array):
    """Converts Keepa's [keepa_min, price_cents, ...] array into a daily pandas Series."""
    if not raw_array or len(raw_array) < 2:
        return pd.Series(dtype=float)

    timestamps = []
    prices = []
    for k_min, val in zip(raw_array[::2], raw_array[1::2]):
        # Convert Keepa minutes to UTC datetime
        unix_sec = (k_min + 21564000) * 60
        dt = pd.to_datetime(unix_sec, unit="s").normalize()
        # Keepa uses -1 for out of stock; convert cents to dollars
        price = (val / 100.0) if val > 0 else np.nan
        timestamps.append(dt)
        prices.append(price)

    s = pd.Series(prices, index=timestamps)
    # Keep the last recorded price per day
    s = s[~s.index.duplicated(keep="last")]
    return s

@st.cache_data(ttl=3600)
def fetch_keepa_product(api_key: str, asin: str, domain: int = 1):
    """Calls Keepa's /product endpoint using standard urllib (no pip install needed)."""
    params = urllib.parse.urlencode({
        "key": api_key.strip(),
        "domain": domain,  # 1 = amazon.com (US), 2 = UK, 3 = DE, etc.
        "asin": asin.strip(),
        "days": 90,        # Limit history to the last 90 days to save bandwidth
    })
    url = f"https://api.keepa.com/product?{params}"
    req = urllib.request.Request(url, headers={"Accept-Encoding": "gzip"})

    with urllib.request.urlopen(req, timeout=15) as resp:
        raw_bytes = resp.read()
        if resp.info().get("Content-Encoding") == "gzip":
            raw_bytes = gzip.decompress(raw_bytes)
        payload = json.loads(raw_bytes.decode("utf-8"))

    products = payload.get("products", [])
    if not products:
        raise ValueError("No product found for this ASIN on Keepa.")

    product = products[0]
    title = product.get("title") or f"Amazon ASIN: {asin}"
    category_tree = product.get("categoryTree") or []
    category = category_tree[0]["name"] if category_tree else "Amazon Live"

    csv_data = product.get("csv") or []
    # Index 0 = Amazon price, Index 1 = Marketplace New price, Index 4 = List Price
    amazon_series = parse_keepa_csv_series(csv_data[0] if len(csv_data) > 0 else [])
    new_series = parse_keepa_csv_series(csv_data[1] if len(csv_data) > 1 else [])
    list_series = parse_keepa_csv_series(csv_data[4] if len(csv_data) > 4 else [])

    # Prefer Amazon's direct price; fall back to 3rd-party New price where Amazon is out of stock
    selling_series = amazon_series.combine_first(new_series)
    if selling_series.dropna().empty:
        raise ValueError("Keepa has no valid price history for this item.")

    # Reindex to a continuous 90-day daily grid and forward-fill step changes
    end_date = pd.Timestamp.utcnow().tz_localize(None).normalize()
    start_date = end_date - pd.Timedelta(days=89)
    daily_index = pd.date_range(start=start_date, end=end_date, freq="D")

    selling_daily = selling_series.reindex(selling_series.index.union(daily_index)).ffill().reindex(daily_index)
    selling_daily = selling_daily.bfill()

    if not list_series.dropna().empty:
        list_daily = list_series.reindex(list_series.index.union(daily_index)).ffill().reindex(daily_index)
        list_daily = list_daily.bfill().fillna(selling_daily)
    else:
        # If no List Price is recorded by Amazon, use the 90-day high as baseline
        list_daily = pd.Series(selling_daily.max(), index=daily_index)

    df_item = pd.DataFrame({
        "date": daily_index,
        "product": title,
        "category": category,
        "price": selling_daily.values.round(2),
        "list_price": list_daily.values.round(2),
    })

    tokens_left = payload.get("tokensLeft", "Unknown")
    return df_item, tokens_left

# --- 2. SAMPLE CATALOG GENERATOR (FALLBACK DEMO DATA) ---
@st.cache_data
def load_catalog_data():
    dates = pd.date_range(end=pd.Timestamp.today(), periods=90, freq="D")
    np.random.seed(42)

    items = [
        ("Sony WH-1000XM5 Wireless Headphones", "Audio", 328.00, 248.00, 399.99, 399.99, "genuine"),
        ("Ninja Air Fryer Pro 4-in-1", "Kitchen", 89.99, 87.99, 119.99, 149.99, "fake_markup"),
        ("Samsung 990 PRO 2TB NVMe SSD", "Tech", 169.99, 129.99, 249.99, 249.99, "genuine"),
        ("Generic 4K Action Camera Bundle", "Cameras", 59.99, 57.99, 79.99, 139.99, "fake_markup"),
        ("Logitech MX Master 3S Mouse", "Tech", 99.00, 79.99, 99.99, 99.99, "genuine"),
        ("LED Strip Lights 100ft Music Sync", "Home", 18.99, 17.99, 24.99, 49.99, "fake_markup"),
        ("Keurig K-Express Single Serve Maker", "Kitchen", 79.99, 59.00, 89.99, 89.99, "genuine"),
        ("Ergonomic Mesh Office Chair", "Furniture", 149.00, 144.99, 189.99, 299.99, "fake_markup"),
    ]

    frames = []
    for name, cat, norm_p, curr_p, norm_list, curr_list, pattern in items:
        prices = np.random.normal(norm_p, norm_p * 0.025, 90).round(2)
        list_prices = np.full(90, norm_list)
        prices[-6:] = curr_p
        if pattern != "genuine":
            list_prices[-6:] = curr_list

        frames.append(pd.DataFrame({
            "date": dates,
            "product": name,
            "category": cat,
            "price": prices,
            "list_price": list_prices,
        }))

    return pd.concat(frames, ignore_index=True)

# --- 3. HELPER FUNCTION FOR METRICS ---
def calculate_item_stats(item_df):
    item_df = item_df.sort_values("date")
    current_price = float(item_df["price"].iloc[-1])
    current_list = float(item_df["list_price"].iloc[-1])
    median_90d = float(item_df["price"].median())
    lowest_90d = float(item_df["price"].min())
    highest_90d = float(item_df["price"].max())

    supposed_discount = max(((current_list - current_price) / current_list) * 100, 0.0) if current_list > 0 else 0.0
    real_discount = ((median_90d - current_price) / median_90d) * 100 if median_90d > 0 else 0.0
    markup_inflation = supposed_discount - real_discount

    if real_discount >= 15:
        verdict, color = "GENUINE DEAL", "green"
    elif supposed_discount >= 25 and real_discount < 8:
        verdict, color = "FAKE MARKUP", "red"
    else:
        verdict, color = "TYPICAL PRICE", "orange"

    return {
        "current_price": current_price,
        "current_list": current_list,
        "median_90d": median_90d,
        "lowest_90d": lowest_90d,
        "highest_90d": highest_90d,
        "supposed_discount": supposed_discount,
        "real_discount": real_discount,
        "markup_inflation": markup_inflation,
        "verdict": verdict,
        "color": color,
    }

def render_product_analysis(selected_product, item_df):
    stats = calculate_item_stats(item_df)
    st.subheader(selected_product)
    st.markdown(f"### Verdict: :{stats['color']}[**{stats['verdict']}**]")

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Current Price", f"${stats['current_price']:.2f}", f"90d Low: ${stats['lowest_90d']:.2f}", delta_color="off")
    c2.metric("90-Day Median Price", f"${stats['median_90d']:.2f}")
    c3.metric("Supposed Discount", f"{stats['supposed_discount']:.1f}%", f"List: ${stats['current_list']:.2f}", delta_color="off")
    c4.metric(
        "Real Discount vs. Median",
        f"{stats['real_discount']:.1f}%",
        f"{stats['real_discount'] - stats['supposed_discount']:+.1f}% vs advertised"
    )

    col_chart1, col_chart2 = st.columns([2, 1])
    with col_chart1:
        fig_line = go.Figure()
        fig_line.add_trace(go.Scatter(
            x=item_df["date"], y=item_df["list_price"],
            name="Supposed List Price", line=dict(color="#ef4444", dash="dot", width=2)
        ))
        fig_line.add_trace(go.Scatter(
            x=item_df["date"], y=item_df["price"],
            name="Actual Selling Price", line=dict(color="#2563eb", width=3),
            fill="tozeroy", fillcolor="rgba(37, 99, 235, 0.1)"
        ))
        fig_line.add_hline(
            y=stats["median_90d"], line_dash="dash", line_color="#10b981",
            annotation_text=f"90d Median (${stats['median_90d']:.2f})"
        )
        fig_line.update_layout(
            title="90-Day Price History",
            yaxis_title="Price ($)",
            hovermode="x unified",
            template="plotly_white",
            height=380
        )
        st.plotly_chart(fig_line, use_container_width=True)

    with col_chart2:
        fig_bar = go.Figure(data=[
            go.Bar(
                name="Supposed Discount",
                x=["Supposed vs. Real"],
                y=[stats["supposed_discount"]],
                marker_color="#ef4444",
                text=[f"{stats['supposed_discount']:.1f}%"],
                textposition="auto"
            ),
            go.Bar(
                name="Real Discount",
                x=["Supposed vs. Real"],
                y=[stats["real_discount"]],
                marker_color="#10b981",
                text=[f"{stats['real_discount']:.1f}%"],
                textposition="auto"
            )
        ])
        fig_bar.update_layout(
            title="Discount Gap (%)",
            yaxis_title="Discount %",
            barmode="group",
            template="plotly_white",
            height=380
        )
        st.plotly_chart(fig_bar, use_container_width=True)

# --- 4. SIDEBAR CONFIGURATION ---
st.sidebar.title("🏷️ Amazon Deal Tracker")
keepa_api_key = st.sidebar.text_input("Keepa API Key", type="password", help="Get your API key from keepa.com/#!api")
domain_map = {"US (.com)": 1, "UK (.co.uk)": 2, "DE (.de)": 3, "FR (.fr)": 4, "JP (.co.jp)": 5, "CA (.ca)": 6}
selected_domain = domain_map[st.sidebar.selectbox("Amazon Marketplace", list(domain_map.keys()))]

st.sidebar.divider()
page = st.sidebar.radio("Go to Page", ["🔍 Item Search & Analyzer", "🏆 Best & Worst Amazon Deals"])

st.sidebar.divider()
uploaded_file = st.sidebar.file_uploader("Optional: Upload Custom Price CSV", type=["csv"])
if uploaded_file:
    df = pd.read_csv(uploaded_file)
    df["date"] = pd.to_datetime(df["date"])
    if "category" not in df.columns:
        df["category"] = "Uploaded"
else:
    df = load_catalog_data()

# Store fetched Keepa items in session state so they also appear in the Leaderboard
if "live_items" not in st.session_state:
    st.session_state["live_items"] = {}

if st.session_state["live_items"]:
    live_df = pd.concat(st.session_state["live_items"].values(), ignore_index=True)
    df = pd.concat([live_df, df], ignore_index=True)

# ==============================================================================
# PAGE 1: ITEM SEARCH & REAL VS. SUPPOSED DISCOUNT ANALYZER
# ==============================================================================
if page == "🔍 Item Search & Analyzer":
    st.title("🔍 Amazon Item Search & Discount Analyzer")
    st.write("Analyze real 90-day Amazon price histories using Keepa or explore the sample catalog.")

    search_mode = st.radio(
        "Choose Lookup Method:",
        ["Live Amazon Lookup (Keepa API)", "Search Loaded / Sample Catalog"],
        horizontal=True
    )

    if search_mode == "Live Amazon Lookup (Keepa API)":
        url_or_asin = st.text_input(
            "Paste Amazon Product URL or 10-character ASIN",
            placeholder="e.g., https://www.amazon.com/dp/B09XS7JWHH or B09XS7JWHH"
        )
        if st.button("Fetch 90-Day Keepa History", type="primary"):
            if not keepa_api_key:
                st.error("Please enter your Keepa API Key in the left sidebar first.")
            else:
                asin_match = re.search(r"(?:/dp/|/gp/product/|^)([A-Z0-9]{10})(?:[/?]|$)", url_or_asin.strip())
                if not asin_match:
                    st.error("Could not find a valid 10-character ASIN. Check the URL or ASIN format.")
                else:
                    asin = asin_match.group(1)
                    try:
                        with st.spinner(f"Fetching live Keepa data for {asin}..."):
                            item_df, tokens_left = fetch_keepa_product(keepa_api_key, asin, selected_domain)
                            st.session_state["live_items"][asin] = item_df
                            st.success(f"Loaded live Keepa data! (Remaining API tokens: {tokens_left})")
                            render_product_analysis(item_df["product"].iloc[0], item_df)
                    except Exception as e:
                        st.error(f"Keepa API Error: {e}")

    else:
        search_query = st.text_input(
            "Search by product name or category",
            placeholder="Try: Headphones, Air Fryer, SSD, Chair, Logitech..."
        )
        filtered_df = df[
            df["product"].str.contains(search_query, case=False, na=False) |
            df["category"].str.contains(search_query, case=False, na=False)
        ]
        matching_products = filtered_df["product"].unique()

        if len(matching_products) == 0:
            st.warning("No matching items in the loaded catalog.")
        else:
            selected_product = st.selectbox("Select matching item", matching_products)
            item_df = filtered_df[filtered_df["product"] == selected_product]
            render_product_analysis(selected_product, item_df)

# ==============================================================================
# PAGE 2: BEST & WORST DEALS ON AMAZON LEADERBOARD
# ==============================================================================
elif page == "🏆 Best & Worst Amazon Deals":
    st.title("🏆 Best & Worst Deals on Amazon")
    st.write("Ranked across all loaded & Keepa-fetched products by comparing **Real Discount** against **Supposed Discount**.")

    summary_rows = []
    for prod_name, group in df.groupby("product"):
        s = calculate_item_stats(group)
        summary_rows.append({
            "Product": prod_name,
            "Category": group["category"].iloc[0],
            "Current Price": s["current_price"],
            "90d Median": s["median_90d"],
            "Supposed Discount (%)": round(s["supposed_discount"], 1),
            "Real Discount (%)": round(s["real_discount"], 1),
            "Markup Gap (%)": round(s["markup_inflation"], 1),
            "Verdict": s["verdict"]
        })

    summary_df = pd.DataFrame(summary_rows)
    best_deals = summary_df.sort_values("Real Discount (%)", ascending=False).head(4)
    worst_deals = summary_df.sort_values("Markup Gap (%)", ascending=False).head(4)

    col_best, col_worst = st.columns(2)
    with col_best:
        st.subheader("✅ Best Genuine Deals")
        st.dataframe(best_deals[["Product", "Current Price", "90d Median", "Real Discount (%)"]], use_container_width=True, hide_index=True)

    with col_worst:
        st.subheader("🚨 Worst Fake Markups")
        st.dataframe(worst_deals[["Product", "Current Price", "Supposed Discount (%)", "Real Discount (%)"]], use_container_width=True, hide_index=True)

    st.divider()
    melted = summary_df.melt(
        id_vars=["Product"],
        value_vars=["Supposed Discount (%)", "Real Discount (%)"],
        var_name="Discount Type",
        value_name="Percentage"
    )
    fig_compare = px.bar(
        melted, x="Product", y="Percentage", color="Discount Type", barmode="group",
        color_discrete_map={"Supposed Discount (%)": "#ef4444", "Real Discount (%)": "#10b981"},
        height=450
    )
    fig_compare.update_layout(xaxis_tickangle=-25, template="plotly_white")
    st.plotly_chart(fig_compare, use_container_width=True)
