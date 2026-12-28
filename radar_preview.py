"""Read-only Binance radar. Telegram is opt-in; no trading endpoints."""
import argparse
import json
import math
import os
import re
import statistics
import sys
import time
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

SPOT = "https://data-api.binance.vision"
FUTURES = "https://fapi.binance.com"
WATCH = "BMT,HEMI,W,USUAL,REZ,APE,TLM,PLUME,STO,LUMIA,ACE,KITE,LISTA,BANK"
INTERVALS = {"5m": 300000, "15m": 900000, "1h": 3600000, "4h": 14400000}

class RadarError(Exception):
    pass

def request_json(base, path, params=None, payload=None):
    url = base + path + (("?" + urlencode(params)) if params else "")
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request(url, data=data, headers={"User-Agent": "Radarix/preview", "Content-Type": "application/json"})
    for attempt in range(2):
        try:
            with urlopen(req, timeout=12) as response:
                result = json.load(response)
            if isinstance(result, dict) and (result.get("ok") is False or "code" in result and isinstance(result["code"], int) and result["code"] < 0):
                raise RadarError("Servis olumsuz yanıt verdi")
            return result
        except HTTPError as exc:
            if exc.code >= 500 and attempt == 0 and payload is None:
                time.sleep(1)
                continue
            raise RadarError(f"HTTP {exc.code}") from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise RadarError("Ağ/TLS veya JSON yanıt hatası") from None

def number(value):
    v = float(value)
    if not math.isfinite(v):
        raise ValueError("Geçersiz sayı")
    return v

def closed_candles(rows, now_ms, interval_ms):
    data = [r for r in rows if int(r[6]) < now_ms]
    if len(data) < 22 or now_ms - int(data[-1][6]) > interval_ms * 2:
        raise RadarError("Yeterli/güncel kapanmış mum yok")
    if any(int(b[0])-int(a[0]) != interval_ms for a,b in zip(data,data[1:])):
        raise RadarError("Mum serisinde boşluk var")
    return data

def analyse(symbol, spot, ratio, oi, mark, now_ms, interval):
    ms = INTERVALS[interval]
    rows = closed_candles(spot, now_ms, ms)
    latest = rows[-1]
    close = number(latest[4])
    if close <= 0:
        raise RadarError("Geçersiz fiyat")
    prior = rows[-21:-1]
    average = statistics.mean(number(r[7]) for r in prior)
    volume = number(latest[7])
    if average <= 0 or volume <= 0:
        raise RadarError("Hacim verisi yetersiz")
    buy = number(latest[10]) / volume
    if not 0 <= buy <= 1:
        raise RadarError("Spot alım verisi geçersiz")
    change = (close / number(rows[-2][4]) - 1) * 100
    upper = max(number(r[2]) for r in prior)
    lower = min(number(r[3]) for r in prior)
    result = {"symbol":symbol,"interval":interval,"close":close,
              "spot_buy_pct":round(buy*100,2),"volume_multiple":round(volume/average,2),
              "price_change_pct":round(change,3),"candle_close_ms":int(latest[6]),
              "potential_stop_above":upper if upper>close else None,
              "potential_stop_below":lower if lower<close else None,
              "status":"Vadeli veri yok; squeeze değerlendirilmedi"}
    if ratio is None or oi is None or mark is None:
        return result
    if len(ratio)<1 or len(oi)<2:
        raise RadarError("Vadeli geçmiş veri yetersiz")
    r = ratio[-1]; a,b = oi[-2:]
    for timestamp, max_age in [(r["timestamp"], ms*2), (b["timestamp"], ms*2), (mark["time"], 120000)]:
        age=now_ms-int(timestamp)
        if not -60000<=age<=max_age:
            raise RadarError("Vadeli veri eski")
    if abs(int(r["timestamp"])-int(b["timestamp"])) > ms:
        raise RadarError("OI ve hesap oranı zamanları uyuşmuyor")
    if int(b["timestamp"])-int(a["timestamp"])!=ms:
        raise RadarError("OI zaman aralığı uyuşmuyor")
    long = number(r["longAccount"])
    short = number(r["shortAccount"])
    if not (0<=long<=1 and 0<=short<=1 and abs(long+short-1)<.02):
        raise RadarError("Long/short oranı geçersiz")
    previous = number(a["sumOpenInterest"])
    current = number(b["sumOpenInterest"])
    if previous<=0 or current<0:
        raise RadarError("OI geçersiz")
    oi_change = 100*(current/previous-1)
    funding = number(mark["lastFundingRate"])
    price = number(mark["markPrice"])
    if price<=0:
        raise RadarError("Mark fiyatı geçersiz")
    bands=[{"leverage":lev,"long_below":price*(1-1/lev),"short_above":price*(1+1/lev)} for lev in (10,20,50)]
    active = volume/average>=1.5
    ss = short>=.55 and funding<=0 and oi_change>=2 and buy>=.55 and change>0 and active
    ls = long>=.55 and funding>=0 and oi_change>=2 and buy<=.45 and change<0 and active
    status = "Short squeeze izleme adayı" if ss else "Long squeeze izleme adayı" if ls else "Güçlü squeeze koşulları yok"
    result.update(long_accounts_pct=round(long*100,2),short_accounts_pct=round(short*100,2),
                  oi_change_pct=round(oi_change,2),funding_pct=round(funding*100,5),
                  hypothetical_leverage_levels=bands,status=status)
    return result

def scan(symbols, interval, get=request_json, now_ms=None):
    fixed_now = now_ms
    spot_info=get(SPOT,"/api/v3/exchangeInfo")
    spot_symbols={s["symbol"] for s in spot_info["symbols"] if s["status"]=="TRADING" and s["quoteAsset"]=="USDT" and s.get("isSpotTradingAllowed",True)}
    errors=[]; results=[]
    try:
        fi=get(FUTURES,"/fapi/v1/exchangeInfo")
        futures_symbols={s["symbol"] for s in fi["symbols"] if s["status"]=="TRADING" and s["contractType"]=="PERPETUAL" and s["quoteAsset"]=="USDT"}
    except (RadarError, KeyError, TypeError, ValueError):
        futures_symbols=set()
        errors.append("Vadeli piyasa listesi alınamadı; squeeze verisi yok")
    for symbol in symbols:
        if symbol not in spot_symbols:
            errors.append(f"{symbol}: aktif spot paritesi bulunamadı")
            continue
        try:
            spot=get(SPOT,"/api/v3/klines",{"symbol":symbol,"interval":interval,"limit":50})
            ratio=oi=mark=None
            if symbol in futures_symbols:
                try:
                    p={"symbol":symbol,"period":interval,"limit":3}
                    ratio=get(FUTURES,"/futures/data/globalLongShortAccountRatio",p)
                    oi=get(FUTURES,"/futures/data/openInterestHist",p)
                    mark=get(FUTURES,"/fapi/v1/premiumIndex",{"symbol":symbol})
                except RadarError as exc:
                    errors.append(f"{symbol}: vadeli veri alınamadı ({exc})")
                    ratio=oi=mark=None
            now_ms = int(time.time()*1000) if fixed_now is None else fixed_now
            try:
                result=analyse(symbol,spot,ratio,oi,mark,now_ms,interval)
            except (RadarError, KeyError, ValueError, TypeError, IndexError, ZeroDivisionError):
                result=analyse(symbol,spot,None,None,None,now_ms,interval)
                errors.append(f"{symbol}: vadeli analiz doğrulanamadı")
            results.append(result)
        except (RadarError, KeyError, ValueError, TypeError, IndexError, ZeroDivisionError):
            errors.append(f"{symbol}: spot veri eksik veya geçersiz")
    results.sort(key=lambda x: ("izleme adayı" in x["status"],x["volume_multiple"]),reverse=True)
    return results,errors

def message(results, errors, demo=False):
    title="RADARIX | TEST VERİSİ" if demo else "RADARIX | Binance radar önizlemesi"
    lines=[title,datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")]
    footer = []
    if not results: footer.append("Doğrulanabilen parite yok.")
    if errors: footer.append(f"Eksik/hatalı veri: {len(errors)} kayıt")
    footer.append("Bu seviyeler tahmindir; gerçek likidasyon miktarı değildir. Sinyal garanti değildir.")
    shown = 0
    for r in results[:12]:
        block = [f'{r["symbol"]} ({r["interval"]}) • {r["status"]}\nFiyat {r["close"]:.8g} USDT | Mum %{r["price_change_pct"]:+.2f}\nSpot alıcı %{r["spot_buy_pct"]:.1f} / satıcı %{100-r["spot_buy_pct"]:.1f} | Hacim {r["volume_multiple"]:.2f}x']
        if "oi_change_pct" in r:
            block.append(f'Long hesap %{r["long_accounts_pct"]:.1f} | Short hesap %{r["short_accounts_pct"]:.1f} | OI %{r["oi_change_pct"]:+.2f} | Funding %{r["funding_pct"]:+.5f}')
            band=r["hypothetical_leverage_levels"][1]
            block.append(f'20x varsayımsal alt/üst: {band["long_below"]:.8g} / {band["short_above"]:.8g}')
        block.append(f'Olası stop seviyesi alt/üst: {r["potential_stop_below"] or "—"} / {r["potential_stop_above"] or "—"}')
        if len("\n".join(lines + block + footer)) > 3800:
            break
        lines.extend([""] + block)
        shown += 1
    if shown < len(results): lines.append(f"Gösterilen: {shown}/{len(results)} parite")
    return "\n".join(lines + footer)

def telegram(text, get=request_json):
    token=os.environ.get("TELEGRAM_BOT_TOKEN","").strip()
    chat=os.environ.get("TELEGRAM_CHAT_ID","").strip()
    if not token or not chat:
        raise RadarError("TELEGRAM_BOT_TOKEN veya TELEGRAM_CHAT_ID eksik (değerler gösterilmedi)")
    if not re.fullmatch(r"\d+:[A-Za-z0-9_-]+",token):
        raise RadarError("Telegram token biçimi geçersiz")
    try:
        response=get("https://api.telegram.org",f"/bot{token}/sendMessage",payload={"chat_id":chat,"text":text})
    except RadarError as exc:
        raise RadarError(f"Telegram gönderim başarısız: {exc}. 401: token; 400/403: chat ID, bot erişimi veya /start kontrolü.") from None
    if not isinstance(response,dict) or response.get("ok") is not True:
        raise RadarError("Telegram gönderimi onaylamadı")
    print("Telegram gönderimi onaylandı.")

def demo_data(now, interval):
    ms=INTERVALS[interval]; end=(now//ms)*ms
    candles=[]
    for i in range(30):
        t=end-(30-i)*ms
        close=100 if i<29 else 101
        vol=1000 if i<29 else 2400
        buy=vol*(.5 if i<29 else .65)
        candles.append([t,"100","102","98",str(close),"0",t+ms-1,str(vol),20,"0",str(buy),"0"])
    ratio=[{"longAccount":".36","shortAccount":".64","timestamp":end}]
    oi=[{"sumOpenInterest":"1000","timestamp":end-ms},{"sumOpenInterest":"1050","timestamp":end}]
    mark={"lastFundingRate":"-.0003","markPrice":"101","time":now}
    return candles,ratio,oi,mark

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols",default=WATCH)
    parser.add_argument("--interval",choices=INTERVALS,default="15m")
    parser.add_argument("--demo",action="store_true",help="Yapay test verisi; Telegram'a gönderilmez")
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--send",action="store_true",help="Gerçek Telegram gönderimi")
    mode.add_argument("--telegram-test",action="store_true",help="Yalnızca bağlantı test mesajı")
    args=parser.parse_args()
    try:
        if args.demo and (args.send or args.telegram_test):
            raise RadarError("Demo verisi Telegram'a gönderilemez")
        if args.telegram_test:
            telegram("Radarix: Telegram bağlantı testi başarılı.")
            return 0
        now=int(time.time()*1000)
        if args.demo:
            r=analyse("TESTUSDT",*demo_data(now,args.interval),now,args.interval)
            results,errors=[r],[]
        else:
            symbols=list(dict.fromkeys(x.strip().upper() if x.strip().upper().endswith("USDT") else x.strip().upper()+"USDT" for x in args.symbols.split(",") if x.strip()))
            if not symbols or len(symbols)>30 or any(not re.fullmatch(r"[A-Z0-9]{5,25}",s) for s in symbols):
                raise RadarError("1–30 geçerli parite girilmeli")
            results,errors=scan(symbols,args.interval)
        print(message(results,errors,args.demo))
        for error in errors: print(error,file=sys.stderr)
        if not results: return 2
        if args.send: telegram(message(results,errors))
        return 0
    except (RadarError, KeyError, ValueError, TypeError, IndexError) as exc:
        print(f"Radar çalıştırılamadı: {exc if isinstance(exc,RadarError) else 'Beklenmeyen veri şeması'}",file=sys.stderr)
        return 1

if __name__=="__main__":
    sys.exit(main())
