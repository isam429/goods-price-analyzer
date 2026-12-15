import streamlit as st
import json
import urllib.request
import urllib.parse

st.set_page_config(page_title="API Connection Tester", page_icon="🔌", layout="centered")
st.title("🔌 Outbound API Connection Tester")
st.write("Click below to see which public APIs your hosting environment can reach without timing out.")

TEST_APIS = {
    "CheapShark Deals": "https://www.cheapshark.com/api/1.0/deals?title=portal&pageSize=1",
    "Steam Official Store Search": "https://store.steampowered.com/api/storesearch/?term=portal&l=english&cc=US",
    "CoinPaprika Crypto API": "https://api.coinpaprika.com/v1/tickers/btc-bitcoin",
}

if st.button("Run 5-Second Connection Test", type="primary"):
    for name, url in TEST_APIS.items():
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=6) as resp:
                data = resp.read().decode("utf-8")[:120]
                st.success(f"**{name}:** Connected (HTTP {resp.status}) — `{data}...`")
        except Exception as e:
            st.error(f"**{name}:** Failed / Timed Out — `{e}`")
