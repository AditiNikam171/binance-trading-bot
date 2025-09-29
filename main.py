
from typing import Optional
import argparse
import hashlib
import hmac
import logging
import os
import sys
import time
from urllib.parse import urlencode

try:
    import requests
except Exception:
    print("requests library is required. Install with: pip install requests")
    raise

# Constants
TESTNET_BASE = "https://testnet.binancefuture.com"
ORDER_ENDPOINT = "/fapi/v1/order"
PING_ENDPOINT = "/fapi/v1/ping"

# Configure logging
logger = logging.getLogger("BasicBot")
logger.setLevel(logging.DEBUG)
formatter = logging.Formatter("%(asctime)s %(levelname)s: %(message)s")

# Console handler (INFO)
ch = logging.StreamHandler()
ch.setLevel(logging.INFO)
ch.setFormatter(formatter)
logger.addHandler(ch)

# File handler (DEBUG)
fh = logging.FileHandler("bot.log")
fh.setLevel(logging.DEBUG)
fh.setFormatter(formatter)
logger.addHandler(fh)


class BasicBot:

    def __init__(self, api_key: str, api_secret: str, testnet: bool = True):
        self.api_key = api_key
        self.api_secret = api_secret
        self.testnet = testnet
        self.base_url = TESTNET_BASE if self.testnet else "https://testnet.binancefuture.com"

        # Try to import python-binance Client
        self.client = None
        try:
            from binance import Client as BinanceClient
            self.client = BinanceClient(api_key, api_secret)
            logger.debug("python-binance Client available")
        except Exception:
            logger.debug("python-binance not available; using REST calls")

    def _timestamp(self) -> int:
        return int(time.time() * 1000)

    def _sign(self, data: str) -> str:
        return hmac.new(self.api_secret.encode("utf-8"), data.encode("utf-8"), hashlib.sha256).hexdigest()

    def _send_signed_request(self, method: str, path: str, payload: dict):
        params = payload.copy() if payload else {}
        params["timestamp"] = self._timestamp()
        query_string = urlencode(params)
        signature = self._sign(query_string)
        query_string = f"{query_string}&signature={signature}"

        url = self.base_url + path
        headers = {"X-MBX-APIKEY": self.api_key}

        logger.debug(f"REQUEST -> {method} {url} {query_string}")

        if method.upper() == "POST":
            resp = requests.post(url + "?" + query_string, headers=headers, timeout=10)
        elif method.upper() == "DELETE":
            resp = requests.delete(url + "?" + query_string, headers=headers, timeout=10)
        elif method.upper() == "GET":
            resp = requests.get(url + "?" + query_string, headers=headers, timeout=10)
        else:
            raise ValueError("Unsupported method")

        logger.debug(f"RESPONSE {resp.status_code}: {resp.text}")

        if resp.status_code != 200:
            try:
                err = resp.json()
            except Exception:
                err = {"code": resp.status_code, "msg": resp.text}
            raise Exception(f"API error: {err}")

        return resp.json()

    def ping(self):
        url = self.base_url + PING_ENDPOINT
        logger.debug(f"Pinging {url}")
        r = requests.get(url, timeout=5)
        r.raise_for_status()
        return True

    def place_order(self, symbol: str, side: str, order_type: str, quantity: float,
                    price: Optional[float] = None, time_in_force: str = "GTC",
                    stop_price: Optional[float] = None, reduce_only: bool = False,
                    close_position: bool = False):
        side = side.upper()
        order_type = order_type.upper()

        if side not in ("BUY", "SELL"):
            raise ValueError("side must be BUY or SELL")
        if order_type not in ("MARKET", "LIMIT", "STOP_MARKET"):
            raise ValueError("order_type must be MARKET, LIMIT, or STOP_MARKET")
        if order_type == "LIMIT" and price is None:
            raise ValueError("LIMIT orders require a price")
        if order_type == "STOP_MARKET" and stop_price is None:
            raise ValueError("STOP_MARKET orders require a stop_price")

        payload = {
            "symbol": symbol,
            "side": side,
            "type": order_type,
            "quantity": float(quantity),
            "timestamp": self._timestamp()
        }

        if order_type == "LIMIT":
            payload["price"] = price  
            payload["timeInForce"] = time_in_force

        if order_type == "STOP_MARKET":
            payload["stopPrice"] = stop_price  
            if close_position:
                payload["closePosition"] = True
            else:
                payload["reduceOnly"] = reduce_only

        if self.client:
            try:
                params = {k: v for k, v in payload.items() if k != "timestamp"}
                logger.debug("Placing order via python-binance client.futures_create_order")
                resp = self.client.futures_create_order(**params)
                logger.info("Order placed (python-binance)")
                logger.debug(resp)
                return resp
            except Exception as e:
                logger.debug(f"python-binance client failed: {e}; falling back to REST")

        rest_payload = payload.copy()
        rest_payload.pop("timestamp", None)
        return self._send_signed_request("POST", ORDER_ENDPOINT, rest_payload)


def parse_args():
    p = argparse.ArgumentParser(description="Simplified Binance Futures Testnet Trading Bot")
    p.add_argument("--api-key", help="Binance API Key (or set BINANCE_API_KEY env var)")
    p.add_argument("--api-secret", help="Binance API Secret (or set BINANCE_API_SECRET env var)")
    p.add_argument("--symbol", required=True, help="Symbol like BTCUSDT")
    p.add_argument("--side", required=True, choices=["BUY", "SELL"], help="BUY or SELL")
    p.add_argument("--order-type", required=True, choices=["MARKET", "LIMIT", "STOP_MARKET"], help="Order type")
    p.add_argument("--quantity", required=True, type=float, help="Order quantity (float)")
    p.add_argument("--price", type=float, help="Price for LIMIT orders")
    p.add_argument("--stop-price", type=float, help="Stop price for STOP_MARKET orders")
    p.add_argument("--time-in-force", default="GTC", help="Time in force for LIMIT (default GTC)")
    p.add_argument("--testnet", action="store_true", help="Use Binance Futures Testnet base URL")
    p.add_argument("--close-position", action="store_true", help="For STOP_MARKET: closePosition instead of quantity")
    p.add_argument("--reduce-only", action="store_true", help="Set reduceOnly true (for non-closePosition stop orders)")
    return p.parse_args()


def main():
    args = parse_args()
    api_key = args.api_key or os.getenv("BINANCE_API_KEY")
    api_secret = args.api_secret or os.getenv("BINANCE_API_SECRET")
    print("API Key received:", api_key)
    print("API Secret received:", api_secret)


    if not api_key or not api_secret:
        logger.error("API key and secret are required. Provide via CLI or env vars.")
        sys.exit(1)

    bot = BasicBot(api_key=api_key, api_secret=api_secret, testnet=args.testnet)

    try:
        bot.ping()
        logger.info("Connected to Binance Futures Testnet")
    except Exception as e:
        logger.error(f"Connectivity test failed: {e}")

    try:
        resp = bot.place_order(
            symbol=args.symbol,
            side=args.side,
            order_type=args.order_type,
            quantity=args.quantity,
            price=args.price,
            time_in_force=args.time_in_force,
            stop_price=args.stop_price,
            close_position=args.close_position,
            reduce_only=args.reduce_only
        )
        logger.info("Order response:")
        logger.info(resp)
        print("ORDER_PLACED", resp)
    except Exception as e:
        logger.exception(f"Failed to place order: {e}")
        print("ORDER_FAILED", str(e))


if __name__ == "__main__":
    main()
