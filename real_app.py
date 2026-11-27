"""
Simple Stock Trading Simulator (Streamlit + yfinance)

Run it with:   streamlit run app.py

How the file is organised (read it top to bottom):
    1. Settings        - the stock list and the starting money
    2. Saving/loading  - the portfolio is saved in portfolio.json so it survives a restart
    3. Getting prices  - all market data comes from yfinance (Yahoo Finance)
    4. Trading logic   - buy, sell and the profit/loss calculations
    5. Page design     - a little HTML/CSS to make the page look nice
    6. The screens     - sidebar + 6 tabs
"""
import json
from datetime import datetime
from pathlib import Path

import pandas as pd
from plotly import graph_objects as go
import streamlit as st
import yfinance as yf
from plotly import subplots

st.set_page_config(page_title="Stock Trading Simulator", page_icon="📈", layout="wide")


# ═════════════════════════════════════════════════════════════════════════════
# 1. SETTINGS
# ═════════════════════════════════════════════════════════════════════════════
START_CASH = 1_000_000  # ₹10 lakh of virtual money
SAVE_FILE = Path(__file__).parent / "portfolio.json"

# 12 Indian stocks. ".NS" means the NSE exchange (this is how Yahoo Finance names them).
STOCKS = {
    "RELIANCE.NS": "Reliance Industries",
    "TCS.NS": "Tata Consultancy Services",
    "INFY.NS": "Infosys",
    "HDFCBANK.NS": "HDFC Bank",
    "ICICIBANK.NS": "ICICI Bank",
    "SBIN.NS": "State Bank of India",
    "ITC.NS": "ITC",
    "BHARTIARTL.NS": "Bharti Airtel",
    "LT.NS": "Larsen & Toubro",
    "MARUTI.NS": "Maruti Suzuki",
    "SUNPHARMA.NS": "Sun Pharma",
    "HINDUNILVR.NS": "Hindustan Unilever",
}


def inr(amount):
    """Show money the Indian way. Example: 1000000 -> ₹10,00,000.00"""
    sign = "-" if amount < 0 else ""
    whole, decimals = f"{abs(amount):.2f}".split(".")
    if len(whole) > 3:
        last3, rest = whole[-3:], whole[:-3]
        groups = []
        while len(rest) > 2:  # Indian style groups the remaining digits in twos
            groups.insert(0, rest[-2:])
            rest = rest[:-2]
        if rest:
            groups.insert(0, rest)
        whole = ",".join(groups + [last3])
    return f"{sign}₹{whole}.{decimals}"


# ═════════════════════════════════════════════════════════════════════════════
# 2. SAVING AND LOADING THE PORTFOLIO
# ═════════════════════════════════════════════════════════════════════════════
def new_portfolio():
    """A brand new account: all cash, nothing bought yet."""
    return {
        "cash": START_CASH,
        "holdings": {},          # {"TCS.NS": {"qty": 10, "avg_price": 3500.0}}
        "trades": [],            # every buy and sell, in order
        "realized_pnl": 0.0,     # profit/loss from shares already SOLD
        "total_charges": 0.0,    # brokerage + other charges paid so far
        "brokerage_pct": 0.05,   # settings the user can change in the sidebar
        "other_pct": 0.12,
    }


def load_portfolio():
    """Read portfolio.json if it exists, otherwise start fresh."""
    if SAVE_FILE.exists():
        return json.loads(SAVE_FILE.read_text())
    return new_portfolio()


def save_portfolio(p):
    """Write the portfolio to disk. Called after every trade."""
    SAVE_FILE.write_text(json.dumps(p, indent=2))


# ═════════════════════════════════════════════════════════════════════════════
# 3. GETTING PRICES FROM YFINANCE
# ═════════════════════════════════════════════════════════════════════════════
@st.cache_data(ttl=300)  # remember the answer for 5 minutes so the app stays fast
def get_history(symbol, period):
    """Download OHLCV (Open, High, Low, Close, Volume) bars. One row per day."""
    df = yf.Ticker(symbol).history(period=period)
    if df.empty:
        raise ValueError(f"Yahoo Finance returned no data for {symbol}")
    df = df[["Open", "High", "Low", "Close", "Volume"]].copy()
    df.index = df.index.tz_localize(None)  # remove the timezone to keep things simple
    return df


def get_price_info(symbol):
    """Latest price, yesterday's close and today's high/low. Returns None if Yahoo fails."""
    try:
        df = get_history(symbol, "5d")
    except Exception:
        return None
    last = df.iloc[-1]
    previous_close = df["Close"].iloc[-2] if len(df) > 1 else last["Open"]
    return {
        "price": float(last["Close"]),
        "previous_close": float(previous_close),
        "open": float(last["Open"]),
        "high": float(last["High"]),
        "low": float(last["Low"]),
        "volume": int(last["Volume"]),
    }


# ═════════════════════════════════════════════════════════════════════════════
# 4. TRADING LOGIC
# ═════════════════════════════════════════════════════════════════════════════
def calc_charges(p, trade_value):
    """Brokerage + other charges (STT, GST, exchange fees...) as a % of the trade value."""
    brokerage = trade_value * p["brokerage_pct"] / 100
    other = trade_value * p["other_pct"] / 100
    return round(brokerage + other, 2)


def buy_stock(p, symbol, qty, price):
    """Buy shares. Returns (True/False, message)."""
    value = qty * price
    charges = calc_charges(p, value)
    total_cost = value + charges

    # Rule: you cannot buy more than the cash you have
    if total_cost > p["cash"]:
        return False, f"Not enough cash. This order costs {inr(total_cost)} but you only have {inr(p['cash'])}."

    # Average purchase price = (old shares x old average + new shares x new price) / total shares
    old = p["holdings"].get(symbol, {"qty": 0, "avg_price": 0.0})
    new_qty = old["qty"] + qty
    new_avg = (old["qty"] * old["avg_price"] + value) / new_qty
    p["holdings"][symbol] = {"qty": new_qty, "avg_price": round(new_avg, 4)}

    p["cash"] = round(p["cash"] - total_cost, 2)  # buying REDUCES cash
    p["total_charges"] = round(p["total_charges"] + charges, 2)
    p["trades"].append({
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "symbol": symbol, "side": "BUY",
        "qty": qty, "price": price, "value": round(value, 2), "charges": charges, "pnl": None,
    })
    save_portfolio(p)
    return True, f"Bought {qty} x {symbol} at {inr(price)}. Charges: {inr(charges)}."


def sell_stock(p, symbol, qty, price):
    """Sell shares you own. Returns (True/False, message)."""
    owned = p["holdings"].get(symbol, {"qty": 0, "avg_price": 0.0})

    # Rule: you cannot sell more shares than you own
    if qty > owned["qty"]:
        return False, f"You only own {owned['qty']} shares of {symbol}, so you cannot sell {qty}."

    value = qty * price
    charges = calc_charges(p, value)
    pnl = (price - owned["avg_price"]) * qty  # realized profit/loss for these shares

    p["cash"] = round(p["cash"] + value - charges, 2)  # selling INCREASES cash
    p["realized_pnl"] = round(p["realized_pnl"] + pnl, 2)
    p["total_charges"] = round(p["total_charges"] + charges, 2)

    owned["qty"] -= qty  # selling does not change the average price of what is left
    if owned["qty"] == 0:
        del p["holdings"][symbol]
    p["trades"].append({
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "symbol": symbol, "side": "SELL",
        "qty": qty, "price": price, "value": round(value, 2), "charges": charges, "pnl": round(pnl, 2),
    })
    save_portfolio(p)
    return True, f"Sold {qty} x {symbol} at {inr(price)}. Profit/Loss on this sale: {inr(pnl)}."


def holdings_table(p):
    """One row per stock you own, with current price and unrealized profit/loss."""
    rows = []
    for symbol, h in p["holdings"].items():
        info = get_price_info(symbol)
        price = info["price"] if info else h["avg_price"]  # if Yahoo fails, fall back to cost
        invested = h["qty"] * h["avg_price"]
        value = h["qty"] * price
        rows.append({
            "Symbol": symbol, "Qty": h["qty"], "Avg Buy Price": h["avg_price"], "Current Price": price,
            "Invested": invested, "Current Value": value,
            "Unrealized P&L": value - invested, "Return %": (value - invested) / invested * 100,
        })
    return pd.DataFrame(rows)


def summary(p):
    """All the dashboard numbers in one place."""
    table = holdings_table(p)
    invested = table["Invested"].sum() if not table.empty else 0.0
    holdings_value = table["Current Value"].sum() if not table.empty else 0.0
    unrealized = holdings_value - invested
    portfolio_value = p["cash"] + holdings_value
    return {
        "cash": p["cash"], "invested": invested, "holdings_value": holdings_value,
        "portfolio_value": portfolio_value, "realized": p["realized_pnl"], "unrealized": unrealized,
        # Profit after paying all charges. Charges were already taken out of cash, so:
        # portfolio value - starting cash = realized + unrealized - charges
        "net_profit": portfolio_value - START_CASH,
        "return_pct": (portfolio_value - START_CASH) / START_CASH * 100,
    }


# ═════════════════════════════════════════════════════════════════════════════
# 5. PAGE DESIGN (a little HTML + CSS)
# ═════════════════════════════════════════════════════════════════════════════
st.markdown(
    """
    <style>
    .banner {background: linear-gradient(90deg, #1e3a8a, #0f766e); color: white;
             padding: 18px 24px; border-radius: 12px; margin-bottom: 16px;}
    .banner h1 {margin: 0; font-size: 28px; color: white;}
    .banner p  {margin: 4px 0 0 0; opacity: 0.85;}
    .card {background: #111827; color: white; padding: 16px 18px; border-radius: 12px;
           border-left: 5px solid #3b82f6; margin-bottom: 12px; transition: transform 0.2s;}
    .card:hover {transform: translateY(-4px); box-shadow: 0 6px 18px rgba(0,0,0,0.35);}
    .card .label {font-size: 13px; opacity: 0.7;}
    .card .value {font-size: 24px; font-weight: 700; margin-top: 4px;}
    .card.green {border-left-color: #22c55e;}
    .card.red   {border-left-color: #ef4444;}
    .card.green .value {color: #4ade80;}
    .card.red .value   {color: #f87171;}
    </style>
    <div class="banner">
        <h1>📈 Stock Trading Simulator</h1>
        <p>Practice with ₹10 lakh of virtual money. Prices come live from Yahoo Finance.</p>
    </div>
    """,
    unsafe_allow_html=True,
)


def card(label, value, number=None):
    """A coloured info box. If 'number' is given: green when positive, red when negative."""
    colour = "" if number is None else ("green" if number > 0 else "red" if number < 0 else "")
    st.markdown(
        f'<div class="card {colour}"><div class="label">{label}</div><div class="value">{value}</div></div>',
        unsafe_allow_html=True,
    )


def show_chart(fig):
    """Draw a Plotly chart (works on both old and new Streamlit versions)."""
    try:
        st.plotly_chart(fig, width="stretch")
    except Exception:
        st.plotly_chart(fig, use_container_width=True)


# ═════════════════════════════════════════════════════════════════════════════
# 6. THE SCREENS
# ═════════════════════════════════════════════════════════════════════════════
# Load the saved portfolio once and keep it in session_state while the user clicks around.
if "portfolio" not in st.session_state:
    st.session_state["portfolio"] = load_portfolio()
portfolio = st.session_state["portfolio"]

# Show the result of the last buy/sell (we store it before rerunning the page)
if "message" in st.session_state:
    ok, text = st.session_state.pop("message")
        if ok:
            st.success(text)
        else:
            st.error(text)

# ── Sidebar: stock search, charges, reset ────────────────────────────────────
with st.sidebar:
    st.header("🔎 Find a stock")
    search = st.text_input("Search by symbol or name", placeholder="e.g. TCS or bank")
    matches = [s for s in STOCKS if search.lower() in s.lower() or search.lower() in STOCKS[s].lower()]
    if not matches:
        st.warning("No stock matches your search.")
        matches = list(STOCKS)
    symbol = st.selectbox("Selected stock", matches, format_func=lambda s: f"{s} - {STOCKS[s]}")

    st.header("⚙️ Brokerage & charges")
    portfolio["brokerage_pct"] = st.number_input("Brokerage (% of trade value)", 0.0, 5.0, float(portfolio["brokerage_pct"]), 0.01)
    portfolio["other_pct"] = st.number_input("Other charges: STT, GST, fees (%)", 0.0, 5.0, float(portfolio["other_pct"]), 0.01)
    st.caption("Charged on every buy and sell. Saved with your next trade.")

    if st.button("🔄 Refresh prices"):
        st.cache_data.clear()
        st.rerun()

    st.header("🗑️ Reset")
    if st.checkbox("I want to delete everything and restart") and st.button("Reset portfolio"):
        st.session_state["portfolio"] = new_portfolio()
        save_portfolio(st.session_state["portfolio"])
        st.rerun()

tab_dash, tab_market, tab_trade, tab_port, tab_hist, tab_analytics = st.tabs(
    ["📊 Dashboard", "📈 Market & Charts", "💰 Trade", "💼 Portfolio", "🧾 History", "🏆 Analytics"]
)

# ── Dashboard ────────────────────────────────────────────────────────────────
with tab_dash:
    s = summary(portfolio)
    c1, c2, c3 = st.columns(3)
    with c1:
        card("Cash balance", inr(s["cash"]))
        card("Realized P&L (shares sold)", inr(s["realized"]), s["realized"])
    with c2:
        card("Invested amount", inr(s["invested"]))
        card("Unrealized P&L (shares still held)", inr(s["unrealized"]), s["unrealized"])
    with c3:
        card("Portfolio value (cash + shares)", inr(s["portfolio_value"]))
        card("Total return after charges", f"{s['return_pct']:+.2f}%", s["net_profit"])
    st.caption(f"Charges paid so far: {inr(portfolio['total_charges'])}.  "
               f"Check: realized + unrealized - charges = {inr(s['realized'] + s['unrealized'] - portfolio['total_charges'])} "
               f"= portfolio value - {inr(START_CASH)} = {inr(s['net_profit'])}")

# ── Market data and charts ───────────────────────────────────────────────────
with tab_market:
    st.subheader("Latest prices of all 12 stocks")
    with st.spinner("Loading data from Yahoo Finance..."):
        rows = []
        for sym, name in STOCKS.items():
            info = get_price_info(sym)
            if info:
                change = (info["price"] / info["previous_close"] - 1) * 100
                rows.append({"Symbol": sym, "Company": name, "Open": info["open"], "High": info["high"],
                             "Low": info["low"], "Close": info["price"], "Change %": round(change, 2), "Volume": info["volume"]})
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True)
    else:
        st.error("Could not load any data from Yahoo Finance. Check your internet and press 'Refresh prices'.")

    st.subheader(f"Price chart: {symbol} - {STOCKS[symbol]}")
    period = st.radio("Time range", ["1mo", "3mo", "6mo", "1y", "5y"], index=2, horizontal=True)
    show_avg = st.checkbox("Show 20-day and 50-day moving averages", value=True)
    try:
        df = get_history(symbol, period)
        # Two charts in one: candles on top, volume bars underneath
        fig = subplots.make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.75, 0.25], vertical_spacing=0.04)
        fig.add_trace(go.Candlestick(x=df.index, open=df["Open"], high=df["High"], low=df["Low"], close=df["Close"],
                                     increasing_line_color="#26a69a", decreasing_line_color="#ef5350", name="Price"), row=1, col=1)
        if show_avg:
            fig.add_trace(go.Scatter(x=df.index, y=df["Close"].rolling(20).mean(), name="20-day avg", line=dict(color="orange")), row=1, col=1)
            fig.add_trace(go.Scatter(x=df.index, y=df["Close"].rolling(50).mean(), name="50-day avg", line=dict(color="royalblue")), row=1, col=1)
        colours = ["#26a69a" if c >= o else "#ef5350" for o, c in zip(df["Open"], df["Close"])]
        fig.add_trace(go.Bar(x=df.index, y=df["Volume"], marker_color=colours, name="Volume"), row=2, col=1)
        fig.update_layout(height=600, xaxis_rangeslider_visible=False, margin=dict(l=10, r=10, t=10, b=10))
        fig.update_xaxes(rangebreaks=[dict(bounds=["sat", "mon"])])  # skip weekends
        show_chart(fig)
        st.download_button("⬇️ Download this OHLCV data (CSV)", df.to_csv().encode(), file_name=f"{symbol}_{period}.csv", mime="text/csv")
    except Exception as error:
        st.error(f"Could not load the chart: {error}")

# ── Trade (buy / sell) ───────────────────────────────────────────────────────
with tab_trade:
    st.subheader(f"Trade {symbol} - {STOCKS[symbol]}")
    info = get_price_info(symbol)
    if info is None:
        st.error("Could not get a price from Yahoo Finance, so trading is paused. Press 'Refresh prices' in the sidebar.")
    else:
        owned = portfolio["holdings"].get(symbol, {"qty": 0, "avg_price": 0.0})
        c1, c2, c3 = st.columns(3)
        c1.metric("Last price", inr(info["price"]), f"{(info['price'] / info['previous_close'] - 1) * 100:+.2f}%")
        c2.metric("Today's low - high", f"{info['low']:.2f} - {info['high']:.2f}")
        c3.metric("You own", f"{owned['qty']} shares")

        side = st.radio("What do you want to do?", ["Buy", "Sell"], horizontal=True)
        qty = st.number_input("Quantity (number of shares)", min_value=1, value=10, step=1)
        price = st.number_input("Price per share (₹)", min_value=0.05, value=round(info["price"], 2), step=0.05,
                                key=f"price_{symbol}", help="Defaults to the last price. Must be within today's low-high range.")

        # Show the cost BEFORE the user presses the button
        value = qty * price
        charges = calc_charges(portfolio, value)
        if side == "Buy":
            st.info(f"Order value {inr(value)} + charges {inr(charges)} = **you pay {inr(value + charges)}**. Cash available: {inr(portfolio['cash'])}")
        else:
            st.info(f"Order value {inr(value)} - charges {inr(charges)} = **you receive {inr(value - charges)}**")

        if st.button(f"Place {side} order", type="primary"):
            if not (info["low"] <= price <= info["high"]):
                st.session_state["message"] = (False, f"Price {inr(price)} is outside today's range ({info['low']:.2f} - {info['high']:.2f}).")
            elif side == "Buy":
                st.session_state["message"] = buy_stock(portfolio, symbol, int(qty), float(price))
            else:
                st.session_state["message"] = sell_stock(portfolio, symbol, int(qty), float(price))
            st.rerun()  # refresh the page so every tab shows the new numbers

# ── Portfolio ────────────────────────────────────────────────────────────────
with tab_port:
    table = holdings_table(portfolio)
    if table.empty:
        st.info("You do not own any shares yet. Go to the Trade tab to buy some.")
    else:
        st.dataframe(table.round(2), hide_index=True)
        st.caption("Return % = (current value - invested) / invested. Charges are not included here.")
        st.download_button("⬇️ Download portfolio (CSV)", table.round(2).to_csv(index=False).encode(), file_name="portfolio.csv", mime="text/csv")

# ── Trade history ────────────────────────────────────────────────────────────
with tab_hist:
    if not portfolio["trades"]:
        st.info("No trades yet.")
    else:
        history = pd.DataFrame(portfolio["trades"])
        st.dataframe(history.iloc[::-1], hide_index=True)  # newest first
        st.download_button("⬇️ Download trade history (CSV)", history.to_csv(index=False).encode(), file_name="trade_history.csv", mime="text/csv")

# ── Analytics ────────────────────────────────────────────────────────────────
with tab_analytics:
    if not portfolio["trades"]:
        st.info("Analytics will appear after you make some trades.")
    else:
        history = pd.DataFrame(portfolio["trades"])
        sells = history[history["side"] == "SELL"]
        winners = int((sells["pnl"] > 0).sum())
        losers = int((sells["pnl"] < 0).sum())
        s = summary(portfolio)
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Winning trades", winners)
        c2.metric("Losing trades", losers)
        c3.metric("Win rate", f"{winners / len(sells) * 100:.0f}%" if len(sells) else "-")
        c4.metric("Total return", f"{s['return_pct']:+.2f}%")
        st.caption("A trade is counted when you SELL. It wins if you sold above your average buy price.")

        # Best-performing stocks = profit from sold shares + profit on shares still held
        profit = sells.groupby("symbol")["pnl"].sum() if len(sells) else pd.Series(dtype=float)
        table = holdings_table(portfolio)
        if not table.empty:
            profit = profit.add(table.set_index("Symbol")["Unrealized P&L"], fill_value=0)
        profit = profit.sort_values(ascending=False)
        st.subheader("Best-performing stocks (profit in ₹)")
        st.bar_chart(profit)
        st.dataframe(profit.round(2).rename("Total P&L (realized + unrealized)"))
