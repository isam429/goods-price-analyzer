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
        unix_sec = (k_min + 21564000) * 60
        dt = pd.to_datetime(unix_sec, unit="s").normalize()
        price = (val / 100.0) if val > 0 else np.nan
        timestamps.append(dt)
        prices.append(price)

    s = pd.Series(prices, index=timestamps)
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

    selling_series = amazon_series.combine_first(new_series)
    if selling_series.dropna().empty:
        raise ValueError("Keepa has no valid price history for this item.")

    end_date = pd.Timestamp.utcnow().tz_localize(None).normalize()
    start_date = end_date - pd.Timedelta(days=89)
    daily_index = pd.date_range(start=start_date, end=end_date, freq="D")

    selling_daily = selling_series.reindex(selling_series.index.union(daily_index)).ffill().reindex(daily_index)
    selling_daily = selling_daily.bfill()

    if not list_series.dropna().empty:
        list_daily = list_series.reindex(list_series.index.union(daily_index)).ffill().reindex(daily_index)
        list_daily = list_daily.bfill().fillna(selling_daily)
    else:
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

# --- 2. HELPER FUNCTION FOR METRICS ---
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
            name="Supposed List Price", line=dict(color="#ef44
