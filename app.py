import streamlit as st
import pandas as pd
import plotly.graph_objects as go
import numpy as np

st.set_page_config(page_title="Amazon Fake Discount Analyzer", page_icon="🏷️", layout="wide")

# --- 1. SAMPLE DATA GENERATOR (Works out of the box for demos) ---
@st.cache_data
def load_sample_data():
    dates = pd.date_range(end=pd.Timestamp.today(), periods=90, freq="D")
    np.random.seed(42)

    # Product A: "Fake Discount" (Usually $75, list price inflated to $120 before sale to $72)
    prod_a_price = np.random.normal(75, 2, 90).round(2)
    prod_a_price[-5:] = 71.99  # Recent "sale" price
    prod_a_list = np.full(90, 89.99)
    prod_a_list[-5:] = 119.99  # Inflated list price right before sale

    # Product B: "Genuine Deal" (Steady at $150, drops to an actual 90-day low of $109)
    prod_b_price = np.random.normal(150, 3, 90).round(2)
    prod_b_price[-4:] = 109.00
    prod_b_list = np.full(90, 159.99)

    df_a = pd.DataFrame({
        "date": dates,
        "product": "Noise-Canceling Headphones (Fake Deal Example)",
        "price": prod_a_price,
        "list_price": prod_a_list,
    })
    df_b = pd.DataFrame({
        "date": dates,
        "product": "Mechanical Keyboard (Genuine Deal Example)",
        "price": prod_b_price,
        "list_price": prod_b_list,
    })
    return pd.concat([df_a, df_b], ignore_index=True)

# --- 2. SIDEBAR & DATA INPUT ---
st.sidebar.header("Data Source")
uploaded_file = st.sidebar.file_uploader("Upload Price History CSV", type=["csv"])

if uploaded_file:
    df = pd.read_csv(uploaded_file)
    df["date"] = pd.to_datetime(df["date"])
else:
    st.sidebar.info("Using built-in 90-day sample data. Upload a CSV with columns: `date`, `product`, `price`, `list_price` to use your own.")
    df = load_sample_data()

selected_product = st.sidebar.selectbox("Select Product to Analyze", df["product"].unique())
item_df = df[df["product"] == selected_product].sort_values("date")

# --- 3. PRICING ANALYTICS ---
current_price = item_df["price"].iloc[-1]
current_list = item_df["list_price"].iloc[-1]
median_90d = item_df["price"].median()
lowest_90d = item_df["price"].min()

advertised_discount = ((current_list - current_price) / current_list) * 100
real_discount = ((median_90d - current_price) / median_90d) * 100

# Determine Deal Verdict
if real_discount >= 15:
    verdict = "GENUINE DEAL"
    verdict_desc = f"Current price is {real_discount:.1f}% below its 90-day median."
    badge_color = "green"
elif advertised_discount >= 25 and real_discount < 8:
    verdict = "FAKE MARKUP"
    verdict_desc = f"Advertised as {advertised_discount:.0f}% off, but only {real_discount:.1f}% below normal price."
    badge_color = "red"
else:
    verdict = "TYPICAL PRICE"
    verdict_desc = "Price is close to its standard 90-day average."
    badge_color = "orange"

# --- 4. DASHBOARD UI ---
st.title("🏷️ Amazon Price & Fake Discount Analyzer")
st.subheader(selected_product)

st.markdown(f"### Verdict: :{badge_color}[**{verdict}**] — {verdict_desc}")

col1, col2, col3, col4 = st.columns(4)
col1.metric("Current Price", f"${current_price:.2f}")
col2.metric("90-Day Median Price", f"${median_90d:.2f}", f"{-real_discount:.1f}% vs median", delta_color="inverse")
col3.metric("Advertised Discount", f"{advertised_discount:.1f}%", f"List: ${current_list:.2f}", delta_color="off")
col4.metric("True Discount vs. Median", f"{real_discount:.1f}%", f"90d Low: ${lowest_90d:.2f}", delta_color="off")

# --- 5. INTERACTIVE PLOTLY CHART ---
fig = go.Figure()

fig.add_trace(go.Scatter(
    x=item_df["date"], y=item_df["list_price"],
    name="Advertised List Price",
    line=dict(color="#ef4444", width=2, dash="dot")
))

fig.add_trace(go.Scatter(
    x=item_df["date"], y=item_df["price"],
    name="Actual Selling Price",
    line=dict(color="#2563eb", width=3),
    fill="tozeroy",
    fillcolor="rgba(37, 99, 235, 0.1)"
))

fig.add_hline(
    y=median_90d,
    line_dash="dash",
    line_color="#10b981",
    annotation_text=f"90-Day Median (${median_90d:.2f})",
    annotation_position="bottom right"
)

fig.update_layout(
    title="90-Day Price vs. Advertised List Price",
    xaxis_title="Date",
    yaxis_title="Price ($)",
    hovermode="x unified",
    template="plotly_white",
    height=450
)

st.plotly_chart(fig, use_container_width=True)

with st.expander("View Raw Price Log"):
    st.dataframe(item_df.sort_values("date", ascending=False), use_container_width=True)
