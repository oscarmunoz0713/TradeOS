import time
import logging
from datetime import datetime, timezone
import requests

# ── CONFIG ────────────────────────────────────────────────────────────────────
API_KEY    = "PK7N2WAY46PQUHST6ZEE25ZYDC"
SECRET_KEY = "DkWbznEXKnAdRZPUJv6iDeaVgCc8AzErMmELyhb3niJD"
BASE_URL   = "https://paper-api.alpaca.markets"
DATA_URL   = "https://data.alpaca.markets"

WATCHLIST    = ["AAPL", "MSFT", "NVDA", "AMZN", "GOOGL"]
MAX_POSITION = 0.10   # 10% of portfolio per position
SCAN_EVERY   = 300    # seconds (5 minutes)
# ──────────────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-7s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
log = logging.getLogger("TradeOS")

HEADERS = {
    "APCA-API-KEY-ID": API_KEY,
    "APCA-API-SECRET-KEY": SECRET_KEY,
    "Content-Type": "application/json"
}


# ── HELPERS ───────────────────────────────────────────────────────────────────

def get_account():
    r = requests.get(f"{BASE_URL}/v2/account", headers=HEADERS, timeout=10)
    r.raise_for_status()
    return r.json()


def get_positions():
    r = requests.get(f"{BASE_URL}/v2/positions", headers=HEADERS, timeout=10)
    r.raise_for_status()
    return {p["symbol"]: p for p in r.json()}


def get_bars(symbol, limit=40):
    params = {
        "timeframe": "1Hour",
        "limit": limit,
        "feed": "iex",
        "adjustment": "raw"
    }
    r = requests.get(
        f"{DATA_URL}/v2/stocks/{symbol}/bars",
        headers=HEADERS,
        params=params,
        timeout=10
    )
    r.raise_for_status()
    return r.json().get("bars", [])


def place_order(symbol, side, qty):
    body = {
        "symbol": symbol,
        "qty": str(qty),
        "side": side,
        "type": "market",
        "time_in_force": "day"
    }
    r = requests.post(f"{BASE_URL}/v2/orders", headers=HEADERS, json=body, timeout=10)
    if r.ok:
        log.info(f"  ✓ ORDER PLACED  {side.upper()} {qty}x {symbol}")
        return True
    else:
        log.warning(f"  ✗ Order failed ({symbol}): {r.json().get('message')}")
        return False


def is_market_open():
    r = requests.get(f"{BASE_URL}/v2/clock", headers=HEADERS, timeout=10)
    r.raise_for_status()
    return r.json().get("is_open", False)


# ── INDICATORS ────────────────────────────────────────────────────────────────

def calc_ema(prices, period):
    if len(prices) < period:
        return None
    k = 2 / (period + 1)
    ema = sum(prices[:period]) / period
    for p in prices[period:]:
        ema = p * k + ema * (1 - k)
    return ema


def calc_rsi(prices, period=14):
    if len(prices) < period + 1:
        return None
    changes = [prices[i+1] - prices[i] for i in range(len(prices)-1)]
    recent = changes[-period:]
    gains = sum(c for c in recent if c > 0) / period
    losses = abs(sum(c for c in recent if c < 0)) / period
    if losses == 0:
        return 100
    return 100 - 100 / (1 + gains / losses)


# ── STRATEGY ──────────────────────────────────────────────────────────────────

def run_strategy():
    log.info("━" * 55)
    log.info("Starting scan...")

    # Check market hours
    if not is_market_open():
        log.info("Market is closed — waiting for next open.")
        return

    # Account info
    acct = get_account()
    portfolio_value = float(acct["portfolio_value"])
    buying_power    = float(acct["buying_power"])
    log.info(f"Portfolio: ${portfolio_value:,.2f}  |  Buying Power: ${buying_power:,.2f}")

    # Current positions
    positions = get_positions()
    if positions:
        log.info(f"Open positions: {', '.join(positions.keys())}")
    else:
        log.info("No open positions")

    max_position_value = portfolio_value * MAX_POSITION

    for symbol in WATCHLIST:
        try:
            bars = get_bars(symbol)
            if len(bars) < 25:
                log.info(f"  {symbol}: skipping — not enough data ({len(bars)} bars)")
                continue

            closes = [float(b["c"]) for b in bars]
            current_price = closes[-1]

            ema9  = calc_ema(closes, 9)
            ema21 = calc_ema(closes, 21)
            rsi   = calc_rsi(closes)

            prev_closes = closes[:-1]
            prev_ema9   = calc_ema(prev_closes, 9)
            prev_ema21  = calc_ema(prev_closes, 21)

            if not all([ema9, ema21, rsi, prev_ema9, prev_ema21]):
                continue

            in_position = symbol in positions
            bullish_cross = prev_ema9 < prev_ema21 and ema9 > ema21
            bearish_cross = prev_ema9 > prev_ema21 and ema9 < ema21

            log.info(
                f"  {symbol:<6}  price=${current_price:.2f}  "
                f"EMA9={ema9:.2f}  EMA21={ema21:.2f}  RSI={rsi:.1f}"
                f"{'  [HOLDING]' if in_position else ''}"
            )

            # BUY signal
            if bullish_cross and rsi < 65 and not in_position:
                qty = int(max_position_value / current_price)
                if qty > 0:
                    log.info(f"  🟢 BUY SIGNAL: {symbol} — EMA crossover, RSI={rsi:.1f}")
                    place_order(symbol, "buy", qty)

            # SELL signal
            elif bearish_cross and in_position:
                log.info(f"  🔴 SELL SIGNAL: {symbol} — bearish crossover")
                place_order(symbol, "sell", int(positions[symbol]["qty"]))

            time.sleep(0.5)  # rate limit buffer

        except Exception as e:
            log.error(f"  {symbol}: error — {e}")

    log.info("Scan complete.")


# ── MAIN LOOP ─────────────────────────────────────────────────────────────────

def main():
    log.info("=" * 55)
    log.info("  TradeOS Bot — EMA 9/21 Crossover + RSI Strategy")
    log.info("=" * 55)
    log.info(f"Watchlist: {', '.join(WATCHLIST)}")
    log.info(f"Max position size: {MAX_POSITION*100:.0f}% of portfolio")
    log.info(f"Scan interval: {SCAN_EVERY}s")
    log.info("=" * 55)

    while True:
        try:
            run_strategy()
        except Exception as e:
            log.error(f"Strategy error: {e}")

        log.info(f"Sleeping {SCAN_EVERY}s until next scan...")
        time.sleep(SCAN_EVERY)


if __name__ == "__main__":
    main()
