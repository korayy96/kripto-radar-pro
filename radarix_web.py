import os, sys, time, json, types, yaml, re, hmac, threading, queue
from pathlib import Path
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

os.chdir(Path(__file__).resolve().parent)
os.environ.setdefault("MPLBACKEND", "Agg")
path = ".github/workflows/radarix-coin-query-preview.yml"
with open(path, encoding="utf-8") as f:
    spec = yaml.safe_load(f)
src = next(s["run"] for s in spec["jobs"]["query"]["steps"]
           if s.get("name") == "Coin sorgu dinleyicisi").splitlines()
q = types.ModuleType("radarix_query")
sys.modules[q.__name__] = q
exec(compile("\n".join(src[1:-1]), path, "exec"), q.__dict__)

def atr(rows):
    return statistics.mean(max(r.h-r.l,abs(r.h-p.c),abs(r.l-p.c))
                           for p,r in zip(rows[-15:-1],rows[-14:]))

def pivots(rows,n=2):
    points=[]
    for i in range(n,len(rows)-n):
        w=rows[i-n:i+n+1]
        h,l=rows[i].h,rows[i].l
        top=h==max(x.h for x in w) and sum(x.h==h for x in w)==1
        bot=l==min(x.l for x in w) and sum(x.l==l for x in w)==1
        if top==bot: continue
        t,p=("H",h) if top else ("L",l)
        if points and points[-1][1]==t:
            if (t=="H" and p>points[-1][2]) or (t=="L" and p<points[-1][2]):
                points[-1]=(i,t,p)
        else: points.append((i,t,p))
    return points

def line(a,b,x):
    return a[2]+(b[2]-a[2])*(x-a[0])/(b[0]-a[0])

def detect(rows):
    if len(rows)<30 or min(r.l for r in rows)<=0: return []
    n=len(rows); price=rows[-1].c
    a=max(atr(rows),price*.0005); tol=max(a*.65,price*.003)
    p=pivots(rows); found=[]
    def add(name,side,level,invalid,last,shape):
        if n-1-last>18 or not all(math.isfinite(v) and v>0 for v in (level,invalid)): return
        if (side>0 and price<invalid-tol) or (side<0 and price>invalid+tol): return
        if side*(level-invalid)<=tol: return
        if side*(price-rows[last].c)<a*.25 and abs(price-level)>tol: return
        prev=rows[-2].c
        confirmed=(price>level+tol*.2 and prev>level+tol*.2) if side>0 else (price<level-tol*.2 and prev<level-tol*.2)
        # Avoid presenting an old breakout as a new breakout.
        beyond=lambda r: side*(r.c-level)>tol*.2
        if confirmed:
            first=next((i for i in range(n-2,last,-1) if not beyond(rows[i])),last)+1
            if n-first>5: return
        if not confirmed and (abs(price-level)>max(abs(level-invalid)*.85,2*a) or any(beyond(x) and beyond(y) for x,y in zip(rows[last+1:-1],rows[last+2:]))): return
        found.append(dict(name=name,side=side,state="Teyit (iki kapanış)" if confirmed else "Oluşum adayı",level=level,invalid=invalid,points=shape))
    # Recent alternating extrema for double/triple tops and bottoms, OBO/TOBO.
    for qlen in (3,5):
        for end in range(max(qlen,len(p)-3),len(p)+1):
            q=p[end-qlen:end]
            if len(q)!=qlen or q[-1][0]-q[0][0]<5: continue
            side=1 if q[0][1]=="L" else -1
            extremes=q[::2]; neck=q[1::2]; vals=[x[2] for x in extremes]
            level=neck[0][2] if qlen==3 else line(neck[0],neck[1],n-1)
            inv=min(vals) if side>0 else max(vals)
            depth=side*(statistics.mean(x[2] for x in neck)-statistics.mean(vals))
            if depth<max(2*a,2*tol) or abs(level-statistics.mean(x[2] for x in neck))>max(depth*.6,2*a): continue
            equal=max(vals)-min(vals)<=tol
            if equal and (qlen==3 or abs(neck[0][2]-neck[1][2])<=max(2*a,depth*.35)):
                name=("İkili " if qlen==3 else "Üçlü ")+("dip" if side>0 else "tepe")
                add(name,side,level,inv,q[-1][0],q)
            if qlen==5 and abs(vals[0]-vals[2])<=tol and side*((vals[0]+vals[2])/2-vals[1])>max(tol,a) and abs(neck[0][2]-neck[1][2])<=max(2*a,abs(vals[1]-level)*.5):
                add("TOBO" if side>0 else "OBO",side,level,inv,q[-1][0],q)
    # Pennant: directional impulse, then contracting highs and lows.
    for length in (10,14,18,24):
        start=n-length
        if start<12: continue
        pole_start=rows[start-10].c; pole_end=rows[start].c
        pole=pole_end-pole_start
        if abs(pole)<max(4*a,pole_start*.018): continue
        recent=[x for x in p if x[0]>=start and x[0]<n-1]
        highs=[x for x in recent if x[1]=="H"]; lows=[x for x in recent if x[1]=="L"]
        if len(highs)<2 or len(lows)<2: continue
        side=1 if pole>0 else -1
        hi0,hi1=highs[0],highs[-1]; lo0,lo1=lows[0],lows[-1]
        u=line(hi0,hi1,n-1); l=line(lo0,lo1,n-1)
        if not (hi1[2]<hi0[2]-tol*.25 and lo1[2]>lo0[2]+tol*.25 and u>l): continue
        span=hi0[2]-lo0[2]
        if not (0<u-l<span*.85 and span<abs(pole)*.75): continue
        if max(abs(r.c-pole_end) for r in rows[start:])>abs(pole)*.8: continue
        add("Boğa flaması" if side>0 else "Ayı flaması",side,u if side>0 else l,l if side>0 else u,recent[-1][0],recent)
    unique={}
    for f in found:
        old=unique.get(f["name"])
        if old is None or f["points"][-1][0]>old["points"][-1][0]:
            unique[f["name"]]=f
    return list(unique.values())


# Radarix V3: optional enrichment and readable mobile report.
import math, statistics, io
from datetime import datetime, timezone, timedelta
from urllib.request import Request, urlopen
from urllib.parse import urlencode
from matplotlib.patches import FancyBboxPatch, Rectangle
from matplotlib.ticker import FuncFormatter
import matplotlib.pyplot as plt

GREEN="#49eda9"; RED="#ff718b"; CYAN="#56dfff"; PURPLE="#ce9bff"; AMBER="#ffd166"
BG="#07111f"; PANEL="#101e31"; WHITE="#eef7ff"; MUTED="#b2c7dc"
TZ=timezone(timedelta(hours=3))

def norm_symbol(text):
    return q_original_symbol(text.replace("ı","i").replace("İ","I"))

def fmt(v):
    return f"{v:.7g}" if v is not None else "—"

def reaction(rows, level, tol, support, horizon=4):
    # Same zone touches are one test until price moves away; completed
    # reaction = best signed close within next 4 closed candles.
    last=rows[-48:]
    touches=[i for i,r in enumerate(last) if abs((r.l if support else r.h)-level)<=tol]
    starts=[i for i in touches if i-1 not in touches]
    if not starts: return 0,None
    i=starts[-1]
    if i+horizon>=len(last): return len(starts),None
    origin=last[i].l if support else last[i].h
    values=[]
    for bar in last[i+1:i+1+horizon]:
        if (support and bar.c<level-tol) or (not support and bar.c>level+tol): break
        values.append((bar.c/origin-1)*100)
    if not values: return len(starts),0.0
    return len(starts),max(0,max(values)) if support else min(0,min(values))

def liquidity(rows, tol):
    # Equal swing highs/lows, not a liquidation heatmap or order book.
    recent=rows[-60:]; price=recent[-1].c
    p=pivots(recent)
    result={}
    for name,side in (("upper","H"),("lower","L")):
        points=[(i,v) for i,t,v in p if t==side and ((v>price+tol) if side=="H" else (v<price-tol))]
        clusters=[]
        for i,v in points:
            peers=[(j,w) for j,w in points if abs(w-v)<=tol]
            if len(peers)<2: continue
            lo,hi=min(w for j,w in peers),max(w for j,w in peers)
            if side=="H" and max(r.h for r in recent[max(j for j,w in peers)+1:])>hi+tol: continue
            if side=="L" and min(r.l for r in recent[max(j for j,w in peers)+1:])<lo-tol: continue
            lower=max(1e-15,lo-tol*.35); upper=hi+tol*.35
            if (side=="H" and lower<=price) or (side=="L" and upper>=price): continue
            clusters.append((abs((lo+hi)/2-price),lower,upper,len(peers)))
        result[name]=min(clusters)[1:] if clusters else None
    # A wick outside a prior equal high/low zone, then closing back inside.
    sweep=[]
    for i in range(len(recent)-3,len(recent)):
        older=[(j,t,v) for j,t,v in p if j<i-2]
        r=recent[i]
        for side in ("H","L"):
            vals=[v for j,t,v in older if t==side]
            for v in vals:
                peers=[w for w in vals if abs(w-v)<=tol]
                if len(peers)<2: continue
                if side=="H" and r.h>max(peers)+tol*.35 and r.c<min(peers): sweep.append((i,r.h,"Üst süpürme"))
                if side=="L" and r.l<min(peers)-tol*.35 and r.c>max(peers): sweep.append((i,r.l,"Alt süpürme"))
    result["sweep"]=sweep[-1] if sweep else None
    return result

def parse_ratio(raw,s,now):
    if not isinstance(raw,list): return None
    valid=[]
    for item in raw:
        try:
            if item["symbol"]!=s: continue
            a,b=float(item["longAccount"]),float(item["shortAccount"])
            ts=int(item["timestamp"])
            if 0<=a<=1 and 0<=b<=1 and abs(a+b-1)<=.002 and 0<=now-ts<=1800000:
                valid.append((ts,a,b))
        except (TypeError,ValueError,KeyError,OverflowError): continue
    return max(valid) if valid else None

def futures_ratio(s):
    # Public USD-M account ratio; no API key or order access.
    try:
        url="https://fapi.binance.com/futures/data/globalLongShortAccountRatio?"+urlencode(dict(symbol=s,period="15m",limit=3))
        with urlopen(Request(url,headers={"User-Agent":"Radarix-visual"}),timeout=5) as f:
            return parse_ratio(json.load(f),s,q.fast.ms())
    except (OSError,ValueError,TypeError,RuntimeError): return None

def optional_5m(s):
    try:
        fast=q.fast
        end=fast.ms()//300000*300000-1
        raw=fast.api("klines",symbol=s,interval="5m",limit=100,endTime=end)
        if not isinstance(raw,list) or len(raw)<80 or int(raw[-1][6])!=end: return None
        if any(int(r[6])-int(r[0])!=299999 for r in raw) or any(int(y[0])-int(x[0])!=300000 for x,y in zip(raw,raw[1:])): return None
        bars=[fast.e.Bar(*[float(r[i]) for i in (1,2,3,4,7,10,5)]) for r in raw]
        if any(not all(math.isfinite(v) for v in vars(r).values()) or not 0<r.l<=min(r.o,r.c)<=max(r.o,r.c)<=r.h or not 0<=r.b<=r.q or r.v<0 for r in bars): return None
        if end+1!=fast.ms()//300000*300000: return None
        return fast.e.inspect(bars)
    except (OSError,ValueError,TypeError,RuntimeError,IndexError,KeyError): return None

def text_status(status):
    if status=="AL ADAYI": return status,GREEN
    if status=="DAĞITIM ADAYI": return "SAT UYARISI • Dağıtım adayı",RED
    if status=="TUZAK ŞÜPHESİ": return status,RED
    if status=="BEKLE": return "BEKLE / TUT",AMBER
    return status,AMBER

def render_report(s,rows,d,status,close,quote=None,ratio=None,extra=None,demo=False):
    x=d["15m"]; price=x["c"]; tol=max(x["a"]*.35,price*.001)
    levels=liquidity(rows,tol)
    reactions=[reaction(rows,x[key],tol,side) for key,side in (("support",True),("resistance",False))]
    found=detect(rows)
    # Prefer recent confirmed pattern; draw only when points are visible.
    pattern=max(found,key=lambda f:(f["state"].startswith("Teyit"),f["points"][-1][0])) if found else None
    fig=plt.figure(figsize=(8,13),facecolor=BG)
    def txt(x,y,t,c=WHITE,sz=12,w="normal",ha="left"):
        fig.text(x,y,t,color=c,fontsize=sz,weight=w,ha=ha,va="center")
    def box(x,y,w,h,color):
        fig.add_artist(FancyBboxPatch((x,y),w,h,boxstyle="round,pad=0.007,rounding_size=0.013",transform=fig.transFigure,facecolor=PANEL,edgecolor=color,linewidth=1.6,zorder=0))
    def bar(x,y,w,p,l,r,lc,rc):
        if p is None:
            txt(x,y,"Veri yok / doğrulanamadı",MUTED,12);return
        p=max(0,min(1,p))
        txt(x,y+.019,f"{l} %{p*100:.1f}",lc,11,"bold")
        txt(x+w,y+.019,f"{r} %{(1-p)*100:.1f}",rc,11,"bold","right")
        fig.add_artist(Rectangle((x,y-.006),w*p,.012,transform=fig.transFigure,color=lc,zorder=1))
        fig.add_artist(Rectangle((x+w*p,y-.006),w*(1-p),.012,transform=fig.transFigure,color=rc,zorder=1))
    try:
        txt(.05,.97,"RADARIX",CYAN,28,"bold");txt(.95,.968,"KRİPTO RADAR PRO",MUTED,11,"bold","right")
        txt(.05,.933,s+"  •  SPOT",WHITE,17 if len(s)<15 else 12,"bold")
        txt(.95,.932,"TEMSİLİ TEST" if demo else datetime.fromtimestamp(close/1000,TZ).strftime("%d.%m.%Y %H:%M TSİ"),AMBER if demo else MUTED,10,"bold" if demo else "normal","right")
        label,col=text_status(status)
        box(.05,.861,.90,.045,col);txt(.5,.884,label,col,17,"bold","center")
        txt(.05,.841,"15 dk kapanış: "+fmt(price),WHITE,12,"bold")
        txt(.95,.841,"İşlem: "+fmt(quote[0])+" ("+datetime.fromtimestamp(quote[1]/1000,TZ).strftime("%H:%M:%S")+")" if quote else "Son işlem: doğrulanamadı",MUTED,9,"normal","right")
        ax=fig.add_axes([.065,.549,.86,.275],facecolor=PANEL)
        candles=rows[-60:]
        for i,r in enumerate(candles):
            c=GREEN if r.c>=r.o else RED
            ax.vlines(i,r.l,r.h,color=c,linewidth=1.1)
            ax.add_patch(Rectangle((i-.32,min(r.o,r.c)),.64,max(abs(r.c-r.o),price*.000025),color=c))
        for key,color,lab in (("support",GREEN,"Destek"),("resistance",RED,"Direnç")):
            ax.axhline(x[key],color=color,ls="--",lw=1,label=lab+" "+fmt(x[key]))
        for key,color in (("upper",PURPLE),("lower",AMBER)):
            if levels[key]:
                low,high,_=levels[key]; ax.axhspan(low,high,color=color,alpha=.23)
        if pattern:
            pts=[(i-(len(rows)-len(candles)),v) for i,t,v in pattern["points"] if i>=len(rows)-len(candles)]
            if len(pts)>=2: ax.plot(*zip(*pts),color=CYAN,ls=":",marker="o",ms=3,lw=1.7)
        if levels["sweep"]:
            i,v,lab=levels["sweep"];ax.scatter([i],[v],marker="D",color=AMBER,s=38,zorder=6)
        ax.set_xlim(-1,len(candles));ax.set_xticks([]);ax.yaxis.tick_right()
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v,pos:fmt(v)))
        ax.tick_params(colors=MUTED,labelsize=9);ax.grid(axis="y",alpha=.15)
        ax.legend(loc="best",facecolor=BG,labelcolor=WHITE,fontsize=9)
        for sp in ax.spines.values(): sp.set_color("#30445b")
        for xx,key,c,title,sub in ((.05,"upper",PURPLE,"↑ ÜST LİKİDİTE","Short varsa sıkışma bölgesi"),(.515,"lower",AMBER,"↓ ALT LİKİDİTE","Long varsa tasfiye bölgesi")):
            box(xx,.448,.435,.083,c);txt(xx+.017,.514,title,c,13,"bold")
            z=levels[key];txt(xx+.017,.49,f"{fmt(z[0])} – {fmt(z[1])}" if z else "Belirgin küme yok",WHITE,10 if z and len(fmt(z[0])+fmt(z[1]))>16 else 14,"bold")
            txt(xx+.017,.464,sub if z else "Eşit dip/tepe kümesi bulunmadı",MUTED,9)
        txt(.5,.432,"Tahmini stop bölgeleri • Gerçek tasfiye haritası değildir",MUTED,10,"normal","center")
        for xx,key,c,title,data in ((.05,"support",GREEN,"DESTEK",reactions[0]),(.515,"resistance",RED,"DİRENÇ",reactions[1])):
            box(xx,.326,.435,.086,c);txt(xx+.017,.393,title+"  "+fmt(x[key]),c,13,"bold")
            count,pct=data
            txt(xx+.017,.369,f"{pct:+.2f}%" if pct is not None else "Tepki ölçülmedi",WHITE,21 if pct is not None else 12,"bold")
            txt(xx+.017,.342,f"{count} test • "+("son yükseliş" if key=="support" else "son düşüş"),MUTED,10)
        txt(.5,.309,"Son testten sonraki 4 mum (1 saat) • Olasılık değil",MUTED,9,"normal","center")
        box(.05,.231,.90,.061,GREEN);txt(.067,.277,"SPOT İŞLEM BASKISI  •  Son 3 saat",WHITE,12,"bold")
        bar(.067,.244,.866,x["buy"],"Alıcı","Satıcı",GREEN,RED)
        box(.05,.146,.90,.063,CYAN);txt(.067,.194,"VADELİ LONG / SHORT  •  Hesap oranı",WHITE,12,"bold")
        bar(.067,.161,.866,ratio[1] if ratio else None,"Long","Short",CYAN,RED)
        txt(.05,.125,"Formasyon: "+(pattern["name"]+" • "+("Teyit" if pattern["state"].startswith("Teyit") else "Aday") if pattern else "Belirgin aday yok"),CYAN,12,"bold")
        txt(.05,.108,f"Hacim {x['volume']:.2f}x • Birikim {x['acc']}/5 • "+("Sahte kırılım şüphesi" if x["fake"] or d["1h"]["fake"] else "Sahte kırılım saptanmadı"),WHITE,10)
        def arrow(a):
            if not a:return "—"
            return "↑" if a["move"]>.005 else "↓" if a["move"]<-.005 else "→"
        txt(.05,.085,"YÖN   "+"    ".join(k+" "+arrow(v) for k,v in [("5dk",extra),("15dk",x),("1sa",d["1h"]),("4sa",d["4h"])]),WHITE,12,"bold")
        txt(.05,.061,"Süpürme: "+(levels["sweep"][2] if levels["sweep"] else "Son 3 mumda saptanmadı")+"  •  Balina: doğrulanmış veri yok",MUTED,9)
        txt(.05,.039,"Deneysel analiz • Spot değerlendirme • Kazanç garantisi yok",MUTED,10)
        buf=io.BytesIO();fig.savefig(buf,format="png",dpi=150,facecolor=BG);return buf.getvalue()
    finally: plt.close(fig)

def visual_report(s):
    fast=q.fast
    info=fast.api("exchangeInfo",symbol=s)
    if not any(v["symbol"]==s and v["status"]=="TRADING" and v["quoteAsset"]=="USDT" and v.get("isSpotTradingAllowed") is True for v in info["symbols"]):
        return q.say(s+" aktif Binance Spot USDT paritesi değil.")
    status,rows,d,close=fast.inspect(s)
    extra=optional_5m(s)
    ratio=futures_ratio(s)
    quote=None
    try: quote=fast.quote(s)
    except (ValueError,KeyError,IndexError,TypeError,OSError,RuntimeError): pass
    fresh=quote is not None and close==fast.ms()//900000*900000 and abs(quote[0]/d["15m"]["c"]-1)<=fast.MAX_DRIFT and fast.ms()-quote[2]<=5000
    label=status if fresh else "YENİDEN KONTROL GEREKLİ"
    image=render_report(s,rows,d,label,close,quote,ratio,extra)
    if fresh and (close!=fast.ms()//900000*900000 or fast.ms()-quote[2]>5000):
        fresh=False
        image=render_report(s,rows,d,"YENİDEN KONTROL GEREKLİ",close,quote,ratio,extra)
    caption=s+" | "+(status if fresh else "YENİDEN KONTROL GEREKLİ")
    caption+="\n15 dk kapanış: "+fmt(d["15m"]["c"])
    caption+="\nFiyat ve bölgeler: Binance. Likidite tahmini; tepki yüzdeleri gerçekleşen harekettir."
    if not fresh: caption+="\nGüncel sinyal teyit edilmedi."
    q.fast.e.send(image,caption)

q_original_symbol=q.symbol
q.symbol=norm_symbol
q.report=visual_report

secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
enabled = os.getenv("RADARIX_ENABLE_WEBHOOK") == "1"
ready = bool(q.TOKEN and q.CHAT and re.fullmatch(r"[A-Za-z0-9_-]{32,256}", secret))
jobs = queue.Queue(maxsize=4)
seen = deque(maxlen=1024)
lock = threading.Lock()

def worker():
    while True:
        msg = jobs.get()
        try:
            s = q.symbol(msg)
            if not s:
                q.say(q.HELP)
            elif q.fast.STOP.is_set():
                q.say("Veri güvenlik sınırı: analiz durduruldu.")
            else:
                q.report(s)
        except (Exception, SystemExit):
            print("Coin sorgusu tamamlanamadı.", flush=True)
            try:
                q.say("Güncel veri veya gönderim doğrulanamadı. Sinyal üretilmedi.")
            except (Exception, SystemExit):
                pass
        finally:
            jobs.task_done()

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, body=b""):
        self.send_response(status)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/health"):
            self.reply(200, b"RADARIX TEST OK")
        else:
            self.reply(404)

    def do_POST(self):
        if self.path != "/telegram":
            return self.reply(404)
        if not enabled or not ready:
            return self.reply(503)
        header = self.headers.get("X-Telegram-Bot-Api-Secret-Token", "")
        if not hmac.compare_digest(header.encode(), secret.encode()):
            return self.reply(403)
        try:
            self.connection.settimeout(10)
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 65536:
                return self.reply(400)
            u = json.loads(self.rfile.read(n))
            m = u["message"]
            chat = m["chat"]
            uid, msg = u["update_id"], m["text"]
            age = time.time() - m["date"]
            if (chat["type"] != "private" or str(chat["id"]) != q.CHAT
                or not isinstance(uid, int) or not isinstance(msg, str)
                or len(msg) > 100 or not -30 <= age <= 300):
                return self.reply(200)
        except (KeyError, TypeError, ValueError, OSError):
            return self.reply(200)
        with lock:
            if uid in seen:
                return self.reply(200)
            try:
                jobs.put_nowait(msg)
            except queue.Full:
                return self.reply(503)
            seen.append(uid)
        self.reply(200)

def register():
    if not enabled or not ready:
        print("Webhook kapalı veya gizli ayarlar eksik.", flush=True)
        return
    base = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
    if not re.fullmatch(r"https://[a-z0-9-]+\.onrender\.com", base):
        print("Render adresi doğrulanamadı.", flush=True)
        return
    url = base + "/telegram"
    try:
        old = q.api("getWebhookInfo").get("url", "")
        if old and old != url:
            print("Başka webhook aktif; değiştirilmedi.", flush=True)
            return
        if q.api("setWebhook", url=url, secret_token=secret,
                 allowed_updates=["message"], max_connections=1,
                 drop_pending_updates=False) is not True:
            raise RuntimeError()
        print("Radarix webhook hazır.", flush=True)
    except (Exception, SystemExit):
        print("Webhook kurulamadı.", flush=True)

if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", int(os.getenv("PORT", "10000"))), Handler)
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=register, daemon=True).start()
    print("Radarix test sunucusu hazır.", flush=True)
    server.serve_forever()
