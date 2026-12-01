import os
import asyncio
from dotenv import load_dotenv
from metaapi_cloud_sdk import MetaApi
from smc_engine import Config, Bars, SMCSignalEngine

# === CHARGE LE .env ===
load_dotenv()

# === CONFIG EXNESS ===
TOKEN = os.getenv("METAAPI_TOKEN")
ACCOUNT_ID = os.getenv("METAAPI_ACCOUNT_ID")

# TES VRAIS NOMS EXNESS - Compte Standard USD
SYMBOLS = ["XAUUSDm", "GBPUSDm", "BTCUSDm"]
LOT = 0.01
TF_MAP = {"W1": "1w", "H4": "4h", "M15": "15m", "M5": "5m"}

async def get_bars_exness(connection, symbol, timeframe, limit):
    raw = await connection.get_historical_candles(symbol, timeframe, None, limit)
    if not raw:
        raise RuntimeError(f"Pas de bougies pour {symbol} {timeframe}")
    return Bars(
        open=[float(c["open"]) for c in raw],
        high=[float(c["high"]) for c in raw],
        low=[float(c["low"]) for c in raw],
        close=[float(c["close"]) for c in raw],
        time=[c.get("time") for c in raw],
    )

async def open_trade_exness(connection, symbol, signal, decimals):
    side = signal["signal"]
    sl = round(signal["sl"], decimals)
    tp = round(signal["tp"], decimals)
    if side == "BUY":
        order = await connection.create_market_buy_order(symbol, LOT, sl, tp, {"comment": "JARVIS SMC"})
    else:
        order = await connection.create_market_sell_order(symbol, LOT, sl, tp, {"comment": "JARVIS SMC"})
    print(f"✅ {symbol} {side} | Entree: {signal['entry']:.5f} SL: {sl} TP: {tp} Zone: {signal['zone']} | Order: {order.get('orderId')}")
    return order

async def main():
    if not TOKEN or not ACCOUNT_ID:
        print("❌ Mets METAAPI_TOKEN et METAAPI_ACCOUNT_ID dans ton .env")
        print("Exemple .env :")
        print("METAAPI_TOKEN=ton_token_ici")
        print("METAAPI_ACCOUNT_ID=ton_account_id_ici")
        return

    print("Démarrage Jarvis - Exness seule...")
    api = MetaApi(TOKEN)
    account = await api.metatrader_account_api.get_account(ACCOUNT_ID)
    connection = account.get_streaming_connection()
    await connection.connect()
    await connection.wait_synchronized()
    print("✅ Connecté à Exness !")

    # === MOTEURS - 1 PAR SYMBOLE, NOMS EXNESS DIRECTS ===
    engines = {}
    for sym in SYMBOLS:
        cfg = Config(symbol=sym)
        engines[sym] = SMCSignalEngine(cfg)
        print(f"Moteur {sym} -> Mode: {cfg.trading_mode} TF: {cfg.timeframes()}")

    while True:
        try:
            try:
                positions = await connection.get_positions()
            except Exception as e:
                print(f"⚠️ Impossible de lire les positions: {e}")
                positions = []
            open_symbols = {p['symbol'] for p in positions}

            for sym, engine in engines.items():
                # === PROTECTION PAR SYMBOLE : si un symbole bug, les autres continuent ===
                try:
                    # 1. Déjà en position ? On saute
                    if sym in open_symbols:
                        print(f"{sym} -> Déjà en position, on attend")
                        continue

                    # 2. Protection moteur : session, max 2 trades/jour, max loss 50$
                    if not engine.can_trade():
                        continue

                    # 3. On récupère les 3 TF Exness
                    tf_high, tf_mid, tf_low = engine.cfg.timeframes()
                    bars_h = await get_bars_exness(connection, sym, TF_MAP[tf_high], engine.cfg.tf_high_bars)
                    bars_m = await get_bars_exness(connection, sym, TF_MAP[tf_mid], engine.cfg.tf_mid_bars)
                    bars_l = await get_bars_exness(connection, sym, TF_MAP[tf_low], engine.cfg.tf_low_bars)

                    if len(bars_l.close) < 25:
                        print(f"{sym} -> Pas assez de bougies, on attend")
                        continue

                    # 4. LA VRAIE CONNEXION AU MOTEUR
                    result = engine.get_signal(bars_h, bars_m, bars_l)

                    if result:
                        print(f"🚨 {sym} -> {result}")
                        decimals = engine.cfg.spec["decimals"]
                        await open_trade_exness(connection, sym, result, decimals)
                    else:
                        print(f"{sym} -> Pas de signal | Setup: {engine.setup.state}/1 Dir: {engine.setup.direction}")

                except Exception as sym_err:
                    # Erreur sur 1 symbole = on log et on passe au suivant, on ne crash pas tout le bot
                    print(f"⚠️ Erreur sur {sym} : {sym_err} - On passe au suivant")
                    continue

        except Exception as e:
            print(f"⚠️ Erreur globale: {e} - On réessaie dans 10s")
            await asyncio.sleep(10)
            continue

        await asyncio.sleep(60)

if __name__ == "__main__":
    asyncio.run(main())