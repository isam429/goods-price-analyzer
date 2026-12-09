import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import plotly.express as px
import numpy as np
import re

st.set_page_config(page_title="Amazon Deal & Fake Discount Analyzer", page_icon="🏷️", layout="wide")

# --- 1. SAMPLE CATALOG GENERATOR (8 Realistic Amazon Products over 90 Days) ---
@st.cache_data
def load_catalog_data():
    dates = pd.date_range(end=pd.Timestamp.today(), periods=90, freq="D")
    np.random.seed(42)

    items = [
        # (Product Name, Category, Normal Price, Current Price, Normal List, Current List, Pattern)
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

        if pattern == "genuine":
            prices[-6:] = curr_p
        else:
            # Seller inflates list price right before a "sale" while barely dropping actual price
            prices[-6:] = curr_p
            list_prices[-6:] = curr_list

        frames.append(pd.DataFrame({
            "date": dates,
            "product": name,
            "category": cat,
            "price": prices,
            "list_price": list_prices,
        }))

    return pd.concat(frames, ignore_index=True)

# --- 2. HELPER FUNCTION FOR METRICS ---
def calculate_item_stats(item_df):
    item_df = item_df.sort_values("date")
    current_price = float(item_df["price"].iloc[-1])
    current_list = float(item_df["list_price"].iloc[-1])
    median_90d = float(item_df["price"].median())
    lowest_90d = float(item_df["price"].min())
    highest_90d = float(item_df["price"].max())

    supposed_discount = max(((current_list - current_price) / current_list) * 100, 0.0)
    real_discount = ((median_90d - current_price) / median_90d) * 100
    markup_inflation = supposed_discount - real_discount

    if real_discount >= 15:
        verdict = "GENUINE DEAL"
        color = "green"
    elif supposed_discount >= 25 and real_discount < 8:
        verdict = "FAKE MARKUP"
        color = "red"
    else:
        verdict = "TYPICAL PRICE"
        color = "orange"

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

# --- 3. SIDEBAR NAVIGATION & OPTIONAL CSV UPLOAD ---
st.sidebar.title("🏷️ Amazon Deal Tracker")
page = st.sidebar.radio(
    "Go to Page",
    ["🔍 Item Search & Analyzer", "🏆 Best & Worst Amazon Deals"]
)

st.sidebar.divider()
uploaded_file = st.sidebar.file_uploader("Optional: Upload Custom Price CSV", type=["csv"])
if uploaded_file:
    df = pd.read_csv(uploaded_file)
    df["date"] = pd.to_datetime(df["date"])
    if "category" not in df.columns:
        df["category"] = "Uploaded"
else:
    df = load_catalog_data()

# ==============================================================================
# PAGE 1: ITEM SEARCH & REAL VS. SUPPOSED DISCOUNT ANALYZER
# ==============================================================================
if page == "🔍 Item Search & Analyzer":
    st.title("🔍 Amazon Item Search & Discount Analyzer")
    st.write("Search an Amazon item to compare its **supposed (advertised) discount** against its **real 90-day price history**.")

    search_mode = st.radio(
        "Choose Lookup Method:",
        ["Search Tracked Amazon Catalog", "Check Any Custom Amazon Link / Price"],
        horizontal=True
    )

    if search_mode == "Search Tracked Amazon Catalog":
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
            st.warning("No matching items in the tracked catalog. Switch to **Check Any Custom Amazon Link / Price** above to test any item manually.")
        else:
            selected_product = st.selectbox("Select matching item", matching_products)
            item_df = filtered_df[filtered_df["product"] == selected_product]
            stats = calculate_item_stats(item_df)

            st.subheader(selected_product)
            st.markdown(f"### Verdict: :{stats['color']}[**{stats['verdict']}**]")

            # Real vs. Supposed Discount Metrics
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Current Price", f"${stats['current_price']:.2f}", f"90d Low: ${stats['lowest_90d']:.2f}", delta_color="off")
            c2.metric("90-Day Median Price", f"${stats['median_90d']:.2f}")
            c3.metric("Supposed Discount", f"{stats['supposed_discount']:.1f}%", f"List: ${stats['current_list']:.2f}", delta_color="off")
            c4.metric(
                "Real Discount vs. Median",
                f"{stats['real_discount']:.1f}%",
                f"{stats['real_discount'] - stats['supposed_discount']:+.1f}% vs advertised"
            )

            # Side-by-side comparison bar + 90-day line chart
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

    else:
        st.info("Paste an Amazon product URL or name and enter the prices shown on the product page to calculate the true discount.")
        with st.form("custom_item_form"):
            url_or_name = st.text_input("Amazon Product Name or URL", placeholder="https://www.amazon.com/dp/B09XS7JWHH or Sony Headphones")
            col_a, col_b, col_c = st.columns(3)
            curr_p = col_a.number_input("Current Deal Price ($)", min_value=0.01, value=79.99, step=1.00)
            list_p = col_b.number_input("Advertised 'List Price' ($)", min_value=0.01, value=129.99, step=1.00)
            typical_p = col_c.number_input("Typical / 90-Day Price ($)", min_value=0.01, value=84.99, step=1.00)
            submitted = st.form_submit_button("Analyze Item")

        if submitted:
            # Extract ASIN if a full Amazon URL was pasted
            asin_match = re.search(r"/(?:dp|gp/product)/([A-Z0-9]{10})", url_or_name)
            display_title = f"Amazon ASIN: {asin_match.group(1)}" if asin_match else (url_or_name or "Custom Amazon Item")

            supposed = max(((list_p - curr_p) / list_p) * 100, 0.0)
            real = ((typical_p - curr_p) / typical_p) * 100
            inflation = supposed - real

            st.subheader(display_title)
            m1, m2, m3 = st.columns(3)
            m1.metric("Supposed Discount", f"{supposed:.1f}%")
            m2.metric("Real Discount", f"{real:.1f}%")
            m3.metric("Fake Markup Inflation", f"{inflation:.1f}%")

            if real >= 15:
                st.success(f"**GENUINE DEAL:** You are saving {real:.1f}% (${typical_p - curr_p:.2f}) compared to its typical price.")
            elif supposed >= 25 and real < 8:
                st.error(f"**FAKE MARKUP WARNING:** Advertised as {supposed:.1f}% off, but it is only {real:.1f}% below its typical price.")
            else:
                st.warning(f"**AVERAGE PRICE:** Only {real:.1f}% off its normal selling price.")

# ==============================================================================
# PAGE 2: BEST & WORST DEALS ON AMAZON LEADERBOARD
# ==============================================================================
elif page == "🏆 Best & Worst Amazon Deals":
    st.title("🏆 Best & Worst Deals on Amazon")
    st.write("Ranked across all tracked products by comparing **Real Discount** against **Supposed (Advertised) Discount**.")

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
        st.caption("Biggest real price drops below their 90-day median.")
        st.dataframe(
            best_deals[["Product", "Current Price", "90d Median", "Real Discount (%)"]],
            use_container_width=True,
            hide_index=True
        )

    with col_worst:
        st.subheader("🚨 Worst Fake Markups")
        st.caption("Largest gap between advertised % off and real savings.")
        st.dataframe(
            worst_deals[["Product", "Current Price", "Supposed Discount (%)", "Real Discount (%)"]],
            use_container_width=True,
            hide_index=True
        )

    st.divider()
    st.subheader("Supposed vs. Real Discount Across All Tracked Items")

    melted = summary_df.melt(
        id_vars=["Product"],
        value_vars=["Supposed Discount (%)", "Real Discount (%)"],
        var_name="Discount Type",
        value_name="Percentage"
    )

    fig_compare = px.bar(
        melted,
        x="Product",
        y="Percentage",
        color="Discount Type",
        barmode="group",
        color_discrete_map={
            "Supposed Discount (%)": "#ef4444",
            "Real Discount (%)": "#10b981"
        },
        height=450
    )
    fig_compare.update_layout(xaxis_tickangle=-25, template="plotly_white")
    st.plotly_chart(fig_compare, use_container_width=True)
