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

def liquidity(rows, tol, reference=None):
    # Equal swing highs/lows, not a liquidation heatmap or order book.
    recent=rows[-60:]; price=reference if reference is not None else recent[-1].c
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

def flow_from_minutes(raw, end):
    if not isinstance(raw,list) or len(raw)!=240: raise ValueError("Eksik 1dk verisi")
    vals=[]
    for i,r in enumerate(raw):
        if int(r[0])!=end+1-(240-i)*60000 or int(r[6])!=int(r[0])+59999: raise ValueError("Mum zamanı")
        qv,bv=float(r[7]),float(r[10])
        if not all(math.isfinite(x) for x in (qv,bv)) or not 0<=bv<=qv: raise ValueError("Hacim")
        vals.append((qv,bv))
    return {n:sum(b for a,b in vals[-n:])/sum(a for a,b in vals[-n:]) if sum(a for a,b in vals[-n:]) else None for n in (1,5,15,30,60,240)}

def spot_flow(s):
    try:
        end=q.fast.ms()//60000*60000-1
        data=q.fast.api("klines",symbol=s,interval="1m",limit=240,endTime=end)
        result=flow_from_minutes(data,end)
        if q.fast.ms()-end>120000:return {},None
        return result,end+1
    except (ValueError,TypeError,KeyError,IndexError,OSError,RuntimeError): return {},None

def liquidity_v4(rows,tol,reference=None):
    result=liquidity(rows,tol,reference)
    recent=rows[-60:]; price=reference if reference is not None else recent[-1].c
    points=pivots(recent)
    # A single unswept swing is a weaker candidate, not a cluster.
    for name,side in (("upper","H"),("lower","L")):
        if result[name]:continue
        eligible=[]
        for i,t,v in points:
            if t!=side or not (v-tol*.35>price if side=="H" else v+tol*.35<price):continue
            after=recent[i+1:]
            if side=="H" and any(r.h>v+tol*.35 for r in after):continue
            if side=="L" and any(r.l<v-tol*.35 for r in after):continue
            eligible.append((abs(v-price),max(1e-15,v-tol*.35),v+tol*.35,1))
        if eligible: result[name]=min(eligible)[1:]
    return result

# Pump Radar: closed 1h bars, historical analogs, and negative controls.
PUMP_W=24
PUMP_H=24
PUMP_WATCH=("HEMIUSDT","BMTUSDT","WUSDT","USUALUSDT","REZUSDT","KITEUSDT","STOUSDT","HOMEUSDT","PLUMEUSDT","LUMIAUSDT","APEUSDT","TIAUSDT")
PUMP_CACHE={}
PUMP_THRESHOLD=78.0
PUMP_PAGES=3
HOUR=3600000

def hourly_history(s,cutoff,pages=PUMP_PAGES):
    end=cutoff//HOUR*HOUR-1
    key=(s,end,pages)
    if key in PUMP_CACHE:return PUMP_CACHE[key]
    all_rows=[];cursor=end
    for _ in range(pages):
        raw=q.fast.api("klines",symbol=s,interval="1h",limit=1000,endTime=cursor)
        if not isinstance(raw,list) or not raw:break
        if int(raw[-1][6])!=cursor:raise ValueError("Saatlik kapanış eskimiş")
        for i,v in enumerate(raw):
            if int(v[6])!=int(v[0])+HOUR-1 or (i and int(v[0])-int(raw[i-1][0])!=HOUR):raise ValueError("Saatlik mum aralığı")
        group=[]
        for v in raw:
            bar=q.fast.e.Bar(*[float(v[i]) for i in (1,2,3,4,7,10,5)])
            if not all(math.isfinite(x) for x in vars(bar).values()) or not 0<bar.l<=min(bar.o,bar.c)<=max(bar.o,bar.c)<=bar.h or not 0<=bar.b<=bar.q or bar.v<0:raise ValueError("Saatlik mum")
            group.append((int(v[6])+1,bar))
        all_rows=group+all_rows
        cursor=int(raw[0][0])-1
        if len(raw)<1000:break
    if len(all_rows)<PUMP_W or any(b[0]-a[0]!=HOUR for a,b in zip(all_rows,all_rows[1:])):raise ValueError("Geçmiş yetersiz")
    # Keep only current-hour cache to bound free instance memory.
    for old in list(PUMP_CACHE):
        if old[1]!=end:PUMP_CACHE.pop(old,None)
    if len(PUMP_CACHE)>=24:PUMP_CACHE.pop(next(iter(PUMP_CACHE)),None)
    PUMP_CACHE[key]=all_rows
    return all_rows

def pump_features(bars):
    if len(bars)!=PUMP_W:return None
    total=sum(r.q for r in bars)
    if total<12000 or any(r.c<=0 for r in bars):return None
    base=bars[0].c
    path=[math.log(bars[i].c/base) for i in (3,7,11,15,19,23)]
    # Use log price changes and fixed-scale features; absolute price never enters.
    widths=[(r.h-r.l)/r.c for r in bars]
    mean_width=statistics.mean(widths)
    lo=min(r.l for r in bars);hi=max(r.h for r in bars)
    if hi<=lo:return None
    prior_q=sum(r.q for r in bars[:12]);late_q=sum(r.q for r in bars[12:])
    if prior_q<=0 or late_q<=0:return None
    def clip(v,a,b):return max(a,min(b,v))
    buyers=sum(r.b for r in bars)/total
    late_buy=sum(r.b for r in bars[12:])/late_q
    early_buy=sum(r.b for r in bars[:12])/prior_q
    lows=[min(r.l for r in bars[i:i+6]) for i in (0,6,12,18)]
    low_sweep=any(r.l<min(v.l for v in bars[i-6:i]) and r.c>=min(v.l for v in bars[i-6:i]) for i,r in enumerate(bars) if i>=6)
    upper_sweep=any(r.h>max(v.h for v in bars[i-6:i]) and r.c<=max(v.h for v in bars[i-6:i]) for i,r in enumerate(bars) if i>=6)
    f=[clip(v/.10,-3,3) for v in path]+[
        clip(math.log(hi/lo)/.10,0,4),
        clip(mean_width/.025,0,4),
        clip(math.log(late_q/prior_q)/1.5,-3,3),
        (buyers-.5)*4,(late_buy-early_buy)*4,
        clip(math.log(lows[-1]/lows[0])/.10,-3,3),
        (bars[-1].c-lo)/(hi-lo),
        float(low_sweep),float(upper_sweep)]
    # Exclude patterns where the big upward move is already underway.
    runup=max(r.c/min(x.c for x in bars[:i+1])-1 for i,r in enumerate(bars))
    return f,runup

def pump_similarity(a,b):
    # Weighted distance, not probability; fixed experimental threshold.
    weights=[1.3]*6+[1.4,1,1.2,1.2,1,1.2,.8,.5,.5]
    dist=math.sqrt(sum(w*(x-y)**2 for w,x,y in zip(weights,a,b))/sum(weights))
    return 100*math.exp(-dist)

def pump_outcome(bars,future):
    # Close-only rule: +15% before -5%, within following 24 hours.
    base=bars[-1].c
    for n,r in enumerate(future,1):
        move=r.c/base-1
        if move<=-.05:return False,move,n
        if move>=.15:return True,move,n
    return False,future[-1].c/base-1,len(future)

def pump_pool(histories,cutoff):
    cases=[]
    # Fixed 48h spacing avoids overlapping feature and outcome windows.
    # All outcome windows end before the *current* feature window starts.
    latest_allowed=cutoff//HOUR*HOUR-PUMP_W*HOUR
    for sym,rows in histories.items():
        if not rows:continue
        bars=[r for t,r in rows]
        last=next((i for i in range(len(rows)-1,-1,-1) if rows[i][0]<=latest_allowed),-1)
        for e in range(last-PUMP_H,PUMP_W-2,-(PUMP_W+PUMP_H)):
            before=bars[e-PUMP_W+1:e+1];after=bars[e+1:e+1+PUMP_H]
            if len(after)!=PUMP_H:continue
            features=pump_features(before)
            if not features or features[1]>.12:continue
            win,move,hours=pump_outcome(before,after)
            cases.append(dict(symbol=sym,time=rows[e][0],features=features[0],win=win,move=move,hours=hours,shape=[r.c/before[0].c-1 for r in before],future=[r.c/before[0].c-1 for r in after[:hours]]))
    return cases

def pump_match(s,rows,pool,cutoff):
    if len(rows)<PUMP_W or rows[-1][0]!=cutoff//HOUR*HOUR:return None
    bars=[v for t,v in rows[-PUMP_W:]]
    feat=pump_features(bars)
    if not feat:return None
    ranking=sorted(((pump_similarity(feat[0],p["features"]),p) for p in pool),key=lambda z:z[0],reverse=True)
    near=[]; per_symbol={}
    for score,p in ranking:
        if score<PUMP_THRESHOLD or len(near)>=12:break
        if per_symbol.get(p["symbol"],0)>=4:continue
        near.append((score,p));per_symbol[p["symbol"]]=per_symbol.get(p["symbol"],0)+1
    wins=[(score,p) for score,p in near if p["win"]]
    losses=len(near)-len(wins)
    strong=(len(pool)>=60 and len(near)>=8 and len(wins)>=4 and len(wins)>losses and len({p["symbol"] for score,p in wins})>=2 and feat[1]<=.12)
    best=wins[0] if wins else None
    return dict(shape=[r.c/bars[0].c-1 for r in bars],symbol=s,cutoff=rows[-1][0],total=len(pool),matches=len(near),wins=len(wins),other=losses,score=best[0] if best else None,best=best[1] if best else None,alert=strong,already_ran=feat[1]>.12,scope=len({p["symbol"] for p in pool}))

def pump_histories(symbols,cutoff,deadline=None):
    data={}
    for sym in dict.fromkeys(symbols):
        if q.fast.STOP.is_set() or (deadline is not None and time.monotonic()>deadline):break
        try:data[sym]=hourly_history(sym,cutoff)
        except (OSError,ValueError,TypeError,IndexError,KeyError,RuntimeError):continue
    return data

def pump_query(s):
    cutoff=q.fast.ms()
    histories=pump_histories((s,)+PUMP_WATCH[:5],cutoff,time.monotonic()+35)
    if s not in histories:return None
    pool=pump_pool(histories,cutoff)
    return pump_match(s,histories[s],pool,cutoff)

def pump_caption(p):
    if p is None:return "Pump Radarı: geçmiş veri doğrulanamadı."
    if p["already_ran"]:return "Pump Radarı: son 24 saatte hareket başlamış; erken uyarı yok."
    lines=[f"Pump Radarı: {'ERKEN UYARI ADAYI' if p['alert'] else 'Teyit yok'} | {p['scope']} coin / {p['total']} geçmiş pencere",
           f"Benzer: {p['matches']} | +%15'e ulaşan: {p['wins']} | diğer: {p['other']}"]
    if p["best"]:
        b=p["best"];lines.append(f"En yakın yükseliş örneği: {b['symbol']} {datetime.fromtimestamp(b['time']/1000,TZ):%d.%m.%Y %H:%M} | benzerlik %{p['score']:.0f}")
    lines.append("Kural: 24 saat içinde kapanışta +%15, önce -%5 olmadan. Benzerlik başarı olasılığı değildir.")
    return "\n".join(lines)

def render_daily(cutoff,coverage,pool_size,items,demo=False):
    fig=plt.figure(figsize=(9,8),facecolor="#07111f")
    def txt(x,y,t,c=WHITE,size=17,weight="normal"):
        fig.text(x,y,t,color=c,fontsize=size,weight=weight,va="center")
    try:
        txt(.06,.935,"RADARIX",CYAN,38,"bold")
        if demo:txt(.70,.935,"TEMSİLİ TEST",AMBER,13,"bold")
        txt(.06,.86,"GÜNÜN PUMP ADAYLARI",AMBER,25,"bold")
        txt(.06,.80,datetime.fromtimestamp(cutoff/1000,TZ).strftime("%d.%m.%Y %H:%M TSİ"),MUTED,15)
        txt(.06,.745,f"{coverage}/{len(PUMP_WATCH)} coin  •  {pool_size} geçmiş örnek",WHITE,15)
        if not items:
            msg="Erken uyarı adayı yok" if coverage==len(PUMP_WATCH) and pool_size>=60 else "Tarama eksik / aday doğrulanamadı"
            txt(.06,.51,msg,AMBER,24,"bold")
        for i,(p,price) in enumerate(items):
            y=.50-i*.19
            fig.add_artist(FancyBboxPatch((.05,y),.90,.15,boxstyle="round,pad=.007,rounding_size=.012",transform=fig.transFigure,facecolor=PANEL,edgecolor=CYAN,linewidth=2))
            txt(.08,y+.115,f"{i+1}. {p['symbol']}",WHITE,22,"bold")
            txt(.57,y+.115,f"%{p['score']:.0f} benzerlik",AMBER,18,"bold")
            txt(.08,y+.058,f"{p['wins']}/{p['matches']} örnek +%15 koşulunu sağladı",GREEN,15)
            txt(.08,y+.022,"Son işlem: "+fmt(price)+" USDT",MUTED,12)
        txt(.06,.065,"Deneysel takip listesi • Alım sinyali değildir",MUTED,14)
        txt(.06,.027,"Benzerlik, kazanç olasılığı değildir.",AMBER,13,"bold")
        buf=io.BytesIO();fig.savefig(buf,format="png",dpi=150,facecolor=fig.get_facecolor());return buf.getvalue()
    finally:plt.close(fig)

def daily_al_report():
    # Same existing AL criteria; never force a candidate to fill the list.
    fast=q.fast
    fast.deadline=time.monotonic()+75
    candidates=[];checked=0
    for symbol in PUMP_WATCH:
        if fast.STOP.is_set() or time.monotonic()>=fast.deadline:break
        try:
            status,rows,d,close=fast.inspect(symbol)
            quote=fast.quote(symbol)
            now=fast.ms()
            if close!=now//900000*900000 or now-quote[1]>5000 or abs(quote[0]/d["15m"]["c"]-1)>fast.MAX_DRIFT:continue
            checked+=1
            if status=="AL ADAYI":
                candidates.append((symbol,quote[0],quote[1]))
        except (OSError,ValueError,KeyError,TypeError,IndexError,RuntimeError):continue
    lines=["RADARIX | SPOT AL ADAYLARI",f"Doğrulanmış tarama: {checked}/{len(PUMP_WATCH)} coin"]
    if not candidates:lines.append("Kriterleri karşılayan aday yok." if checked==len(PUMP_WATCH) else "Aday doğrulanamadı; tarama eksik.")
    for symbol,price,ts in candidates:
        lines.append(f"{symbol} • {fmt(price)} USDT • {fast.stamp(ts)} TSİ")
    lines.append("Deneysel teknik aday listesi. Anlık emir değil; fiyat yeniden doğrulanmalı.")
    q.say("\n".join(lines))

def pump_auto():
    # Scheduled watchlist-only experimental alert. No trade execution.
    fast=q.fast; cutoff=fast.ms()
    fast.deadline=time.monotonic()+420
    data=pump_histories(PUMP_WATCH,cutoff,fast.deadline-60)
    pool=pump_pool(data,cutoff)
    results=[p for s,rows in data.items() if (p:=pump_match(s,rows,pool,cutoff)) and p["alert"]]
    results.sort(key=lambda p:(p["wins"],p["score"]),reverse=True)
    sent=0; daily=os.getenv("PUMP_DAILY","").lower()=="true"; daily_rows=[]
    for p in results:
        if sent>=3:break
        if fast.STOP.is_set() or fast.ms()//HOUR*HOUR!=p["cutoff"]:break
        # Scheduled once an hour; manual or delayed runs can repeat.
        try:
            symbol=p["symbol"]
            stat,rows,d,close=fast.inspect(symbol)
            if d["15m"]["fake"] or d["1h"]["fake"] or not d["15m"]["liquid"]:continue
            if not daily:
                ratio=futures_ratio(symbol)
                flows,flow_time=spot_flow(symbol)
            quote=fast.quote(symbol)
            if close!=fast.ms()//900000*900000 or abs(quote[0]/d["15m"]["c"]-1)>fast.MAX_DRIFT:continue
            if daily:
                if fast.ms()-quote[2]<=5000 and fast.ms()//HOUR*HOUR==p["cutoff"]:
                    daily_rows.append((p,quote[0]));sent+=1
                continue
            image=render_report(symbol,rows,d,"PUMP ERKEN UYARI",close,quote,ratio,flows=flows,flow_time=flow_time,pump=p)
            if fast.ms()-quote[2]>5000 or fast.ms()//HOUR*HOUR!=p["cutoff"]:continue
            q.fast.e.send(image,"RADARIX | DENEYSEL PUMP ERKEN UYARI\n"+symbol+"\n"+pump_caption(p))
            sent+=1
        except (OSError,ValueError,KeyError,TypeError,IndexError,RuntimeError):continue
    print(f"Pump taraması: {len(data)}/{len(PUMP_WATCH)} coin, {len(pool)} örnek, {sent} uyarı.",flush=True)
    if daily:
        lines=["RADARIX | GÜNÜN PUMP ADAYLARI",datetime.fromtimestamp(cutoff/1000,TZ).strftime("%d.%m.%Y %H:%M TSİ"),f"Takip listesi: {len(data)}/{len(PUMP_WATCH)} coin • {len(pool)} geçmiş pencere"]
        if not daily_rows:lines.append("Doğrulanmış erken uyarı adayı yok." if len(data)==len(PUMP_WATCH) and len(pool)>=60 else "Tarama eksik veya aday doğrulanamadı.")
        for n,(p,price) in enumerate(daily_rows,1):
            lines.append(f"{n}. {p['symbol']} | {fmt(price)} USDT\nBenzerlik %{p['score']:.0f} • {p['wins']}/{p['matches']} benzer örnek +%15 koşulunu sağladı.")
        lines.append("Deneysel takip listesi. Benzerlik başarı olasılığı değildir. Alım emri/sinyali değildir.")
        q.fast.e.send(render_daily(cutoff,len(data),len(pool),daily_rows),"\n\n".join(lines))
        daily_al_report()
    elif os.getenv("GITHUB_EVENT_NAME")=="workflow_dispatch":
        q.say(f"Pump Radar test: {len(data)}/{len(PUMP_WATCH)} coin, {len(pool)} geçmiş pencere, {sent} erken uyarı. Deneysel.")



# V6 experimental minute layer. Closed minute structure and timestamped
# latest trade are distinct. No order execution or profitability prediction.
def minute_snapshot(raw, end):
    flows=flow_from_minutes(raw,end)
    bars=[q.fast.e.Bar(*[float(r[i]) for i in (1,2,3,4,7,10,5)]) for r in raw]
    if any(not all(math.isfinite(v) for v in vars(r).values()) or not
           0<r.l<=min(r.o,r.c)<=max(r.o,r.c)<=r.h or r.v<0 for r in bars):
        raise ValueError("Geçersiz 1dk fiyat")
    return bars,flows

def minute_signal(bars, flows, quote, end, now):
    # No stale trade, old minute, or zero baseline volume may trigger alerts.
    if (len(bars)<60 or quote is None or not
        0<=now-quote[1]<=30000 or not 0<=now-quote[2]<=5000 or
        end+1!=now//60000*60000 or not math.isfinite(quote[0]) or quote[0]<=0):
        return None
    last=bars[-1]; p=quote[0]
    base=statistics.mean(r.q for r in bars[-35:-5])
    if base<=0 or sum(r.q for r in bars[-5:])<1000:return None
    vol=statistics.mean(r.q for r in bars[-5:])/base
    move=p/bars[-6].c-1
    buy=flows.get(5)
    # Locate latest crossing of a fixed, prior 30-minute high. Evaluate
    # the subsequent minutes against that original level, not a moving high.
    event=None
    for i in range(len(bars)-12,len(bars)):
        older=bars[i-30:i]; level=max(r.h for r in older)
        tol=max(level*.001,statistics.mean(r.h-r.l for r in older)*.25)
        if bars[i-1].c<=level+tol and bars[i].c>level+tol:
            # Don't continually reset the level during the same expansion.
            if event is None:event=(i,level,tol)
    state="İZLEME"
    level=None
    if event:
        i,level,tol=event
        after=bars[i+1:]
        below=len(after)>=2 and all(r.c<level-tol for r in after[-2:])
        holding=len(after)>=2 and all(r.c>level+tol for r in after[-2:])
        retested=any(r.l<=level+tol and r.c>=level-tol for r in after)
        if below and p<level-tol:
            state="BAŞARISIZ KIRILIM ADAYI"
        elif holding and p>level+tol and retested:
            state="RETEST TEYİDİ ADAYI"
        elif holding and p>level+tol:
            state="KIRILIM DEVAM ADAYI"
        elif p>=level-tol:
            state="KIRILIM İZLENİYOR"
        else:
            state="GERİ ÇEKİLME / İZLE"
    elif vol>=2 and move>=.008 and buy is not None and buy>=.55:
        state="HACİM / HAREKET UYARISI"
    else:
        prior=bars[-35:-5]
        level=max(r.h for r in prior)
        width=(max(r.h for r in prior)-min(r.l for r in prior))/last.c
        if vol>=1.5 and buy is not None and buy>=.58 and width<=.025 and -.005<=move<=.008 and .0<=level/p-1<=.01:
            state="ERKEN BİRİKİM ADAYI"
        elif p>level*1.001 and vol>=1.5:
            state="ANLIK KIRILIM ADAYI"
    return dict(state=state,level=level,volume=vol,move=move,buy=buy,quote=quote,end=end+1)

def fast_snapshot(s):
    try:
        fast=q.fast
        end=fast.ms()//60000*60000-1
        data=fast.api("klines",symbol=s,interval="1m",limit=240,endTime=end)
        bars,flows=minute_snapshot(data,end)
        quote=fast.quote(s)
        live=minute_signal(bars,flows,quote,end,fast.ms())
        return live,flows,end+1,quote
    except (OSError,ValueError,TypeError,KeyError,IndexError,RuntimeError):
        return None,{},None,None

def fast_caption(live):
    if not live:return "Hızlı radar: güncel veri veya hacim yetersiz."
    b=live["buy"]
    return (f"Hızlı radar: {live['state']}\n"
            f"Son işlem {fmt(live['quote'][0])} ({q.fast.stamp(live['quote'][1])} TSİ)\n"
            f"5dk hareket* %{live['move']*100:+.2f} | Hacim {live['volume']:.2f}x | "
            + (f"Alıcı %{b*100:.1f}" if b is not None else "Alıcı oranı yok")
            + "\n*Son 5 kapalı dakikanın başlangıcından son işleme; deneysel. Seviye: "+fmt(live['level']))

def fast_monitor():
    # Opt-in only. Poll REST, no websocket, no claim of continuous uptime.
    # Dedup is in memory; first snapshot after restart initializes state.
    previous={}; sent={}
    states={"ERKEN BİRİKİM ADAYI","HACİM / HAREKET UYARISI",
            "ANLIK KIRILIM ADAYI","KIRILIM DEVAM ADAYI","RETEST TEYİDİ ADAYI",
            "BAŞARISIZ KIRILIM ADAYI"}
    while not q.fast.STOP.is_set():
        started=time.monotonic()
        for s in PUMP_WATCH:
            if q.fast.STOP.is_set():break
            try:
                live,*_=fast_snapshot(s)
                if not live:continue
                stage=live["state"]; old=previous.get(s); previous[s]=stage
                # Alert only on new stage, once per symbol per 10 minutes.
                if old is None or old==stage or stage not in states:continue
                if time.monotonic()-sent.get(s,-1e9)<600:continue
                if q.fast.ms()-live["quote"][2]>5000:continue
                q.say("RADARIX HIZLI UYARI • "+s+"\n"+fast_caption(live))
                sent[s]=time.monotonic()
            except (Exception,SystemExit):print("Hızlı radar verisi/gönderimi tamamlanamadı.",flush=True)
        time.sleep(max(10,45-(time.monotonic()-started)))


# V7: event-time aggregated spot trades. Complete coverage only, no
# substitution of candle averages for the live tape.
TAPE_WINDOWS=(5,15,30,60)
TAPE_LOCK=threading.Lock()
TAPE={}
TAPE_QUEUE=queue.Queue(maxsize=20)
TAPE_PENDING={}
def tape_reset(symbol):
    TAPE.pop(symbol,None)

def tape_ingest(event,now):
    s=event.get("s")
    if event.get("e")!="aggTrade" or s not in PUMP_WATCH:return
    try:
        ts=int(event["T"]); seq=int(event["a"]); p=float(event["p"]); qty=float(event["q"]); maker=event["m"]
        if type(maker) is not bool or not 0<=now-ts<=5000 or not all(math.isfinite(v) and v>0 for v in (p,qty,p*qty)):raise ValueError()
    except (KeyError,TypeError,ValueError,OverflowError):
        with TAPE_LOCK:tape_reset(s)
        return
    with TAPE_LOCK:
        state=TAPE.get(s)
        if state and seq==state["seq"]:return
        if not state or seq!=state["seq"]+1 or ts<state["last"]:
            state={"start":ts,"seq":seq,"last":ts,"rows":deque()}
            TAPE[s]=state
        state["seq"]=seq;state["last"]=ts;state["price"]=p
        rows=state["rows"]
        rows.append((ts,p,p*qty,not maker))
        while rows and rows[0][0]<now-65000:rows.popleft()
        if len(rows)>100000:tape_reset(s)

def tape_snapshot(s,now):
    with TAPE_LOCK:
        state=TAPE.get(s)
        if not state or not 0<=now-state["last"]<=5000:return None
        rows=list(state["rows"]);start=state["start"];last=state["last"];price=state["price"]
    windows={}
    for n in TAPE_WINDOWS:
        if start>now-n*1000:continue
        w=[v for v in rows if now-n*1000<=v[0]<=now]
        if not w:continue
        a=sum(v[2] for v in w if v[3]);b=sum(v[2] for v in w if not v[3])
        windows[n]={"buy":a,"sell":b,"pct":a/(a+b),"move":price/w[0][1]-1,"count":len(w)}
    return {"price":price,"time":last,"seen":now,"windows":windows}

def tape_stage(t):
    if not t:return None
    a=t["windows"].get(5);b=t["windows"].get(15);c=t["windows"].get(60)
    if not a or not b or not c or a["count"]<3 or b["count"]<5:return None
    av=a["buy"]+a["sell"];bv=b["buy"]+b["sell"];cv=c["buy"]+c["sell"]
    if av<100 or bv<500 or cv<=bv:return None
    acceleration=(bv/15)/((cv-bv)/45)
    if acceleration>=2 and a["pct"]>=.65 and b["pct"]>=.60 and b["move"]>=.004:
        return "ALICI BASKISI ARTIYOR"
    if acceleration>=2 and a["pct"]<=.35 and b["pct"]<=.40 and b["move"]<=-.004:
        return "SATICI BASKISI ARTIYOR"
    return None

def tape_text(s,t):
    if not t:return "Canlı saniyelik veri doğrulanamadı."
    lines=[s+" | Canlı spot işlem baskısı ("+q.fast.stamp(t["time"])+" TSİ)", "Son işlem: "+fmt(t["price"])]
    for n in TAPE_WINDOWS:
        w=t["windows"].get(n)
        if w:lines.append(f"{n} sn: Alıcı %{w['pct']*100:.1f} / Satıcı %{(1-w['pct'])*100:.1f} | {w['buy']:,.0f} / {w['sell']:,.0f} USDT")
        else:lines.append(f"{n} sn: Veri birikiyor")
    return "\n".join(lines)

def stream_error(exc):
    # Only log class and numeric status, never URLs or credentials.
    status=getattr(getattr(exc,"response",None),"status_code",None)
    return type(exc).__name__ + (f" HTTP {status}" if isinstance(status,int) else "")

def tape_connection():
    try:from websockets.sync.client import connect
    except ImportError:
        print("Canlı mod: websockets bağımlılığı eksik.",flush=True);return
    url="wss://stream.binance.com:9443/stream?streams="+"/".join(s.lower()+"@aggTrade" for s in PUMP_WATCH)
    delay=2
    while True:
        try:
            with connect(url,open_timeout=12,close_timeout=3,max_size=262144) as ws:
                delay=2
                with TAPE_LOCK:TAPE.clear()
                while True:
                    msg=json.loads(ws.recv(timeout=30))
                    if isinstance(msg,dict) and isinstance(msg.get("data"),dict):
                        tape_ingest(msg["data"],q.fast.ms())
        except Exception as exc:
            print("Canlı veri akışı kesildi: "+stream_error(exc),flush=True)
        finally:
            with TAPE_LOCK:TAPE.clear()
        time.sleep(delay);delay=min(delay*2,60)

def tape_evaluate():
    # Evaluate every second, separate from network ingestion and Telegram.
    seen={};last_notice={}; streak={}
    while True:
        now=q.fast.ms()
        for s in PUMP_WATCH:
            snap=tape_snapshot(s,now);stage=tape_stage(snap)
            prev=seen.get(s);seen[s]=stage
            streak[s]=streak.get(s,0)+1 if stage and stage==prev else int(bool(stage))
            if stage and streak[s]>=3 and (now-last_notice.get(s,0)>=300000):
                try:
                    TAPE_QUEUE.put_nowait((s,stage,now))
                    last_notice[s]=now
                except queue.Full:pass
        time.sleep(1)

def tape_send():
    while True:
        s,stage,ts=TAPE_QUEUE.get()
        try:
            now=q.fast.ms();snap=tape_snapshot(s,now)
            if now-ts<=5000 and tape_stage(snap)==stage:
                q.say("RADARIX | "+stage+"\n"+tape_text(s,snap)+"\nDeneysel akış uyarısı; AL/SAT emri değildir.")
        except (Exception,SystemExit):print("Canlı uyarı gönderilemedi.",flush=True)
        finally:TAPE_QUEUE.task_done()

def reaction_details(rows,level,tol,support,horizon=4):
    recent=rows[-48:]
    touches=[i for i,r in enumerate(recent) if abs((r.l if support else r.h)-level)<=tol]
    starts=[i for i in touches if i-1 not in touches]
    if not starts:return 0,None,None,None
    i=starts[-1]
    origin=recent[i].l if support else recent[i].h
    if i+horizon>=len(recent):return len(starts),origin,None,None
    values=[]
    for b in recent[i+1:i+1+horizon]:
        if (support and b.c<level-tol) or (not support and b.c>level+tol):break
        values.append(b.c)
    if not values:return len(starts),origin,origin,0.
    dest=max([origin]+values) if support else min([origin]+values)
    return len(starts),origin,dest,(dest/origin-1)*100


def render_report(s,rows,d,status,close,quote=None,ratio=None,extra=None,demo=False,flows=None,flow_time=None,pump=None,live=None,tape=None):
    from matplotlib.patches import Circle, Wedge
    import matplotlib.patheffects as pe
    x=d["15m"]; price=x["c"]; tol=max(x["a"]*.35,price*.001)
    levels=liquidity_v4(rows,tol,quote[0] if quote else None)
    reactions=[reaction_details(rows,x[k],tol,side) for k,side in (("support",True),("resistance",False))]
    found=structures(rows); pattern=max(found,key=lambda f:(f["state"].startswith("Teyit"),f["points"][-1][0])) if found else None
    bg="#020b16"; green="#29ff8a"; red="#ff526c"; cyan="#26e9ff"; amber="#ffcf43"; purple="#df63ff"; white="#f4fbff"; muted="#b5c9d8"
    fig=plt.figure(figsize=(10,25),facecolor=bg)
    Y=lambda v:(4+17*v+(4 if v>=.815 else 0))/25
    H=lambda v:17*v/25
    def axes(a,b,w,h):return fig.add_axes([a,Y(b),w,H(h)])
    def text(a,b,t,c=white,sz=17,bold=False,ha="left",glow=False):
        obj=fig.text(a,Y(b),t,color=c,fontsize=sz,weight="bold" if bold else "normal",ha=ha,va="center",zorder=10)
        if glow:obj.set_path_effects([pe.withStroke(linewidth=5,foreground=c,alpha=.14),pe.Normal()])
        return obj
    def panel(a,b,w,h,c,face="#081a27"):
        for lw,alpha in [(11,.035),(7,.09),(4,.22),(1.8,.95)]:
            fig.add_artist(FancyBboxPatch((a,Y(b)),w,H(h),boxstyle="round,pad=.003,rounding_size=.012",transform=fig.transFigure,facecolor=face if lw==1.8 else "none",edgecolor=c,alpha=alpha,linewidth=lw,zorder=0))
    def fill(a,b,w,h,c):
        if w>0:fig.add_artist(Rectangle((a,Y(b)),w,H(h),transform=fig.transFigure,color=c,linewidth=0,zorder=3))
    def bar(a,b,w,p,h=.012):
        fill(a,b,w,h,"#304151")
        if p is not None:
            fill(a,b,w*p,h,green);fill(a+w*p,b,w*(1-p),h,red)
    def fmt_zone(z):return fmt(z[0])+" – "+fmt(z[1]) if z else "Bölge yok"
    try:
        # Brand mark is geometry, not a static screenshot.
        brand=axes(.035,.915,.115,.067);brand.set_aspect("equal");brand.set_xlim(-1.2,1.2);brand.set_ylim(-1.2,1.2);brand.axis("off")
        for r in (.35,.65,1):brand.add_patch(Circle((0,0),r,fill=False,ec=cyan,lw=1.4,alpha=.85))
        brand.add_patch(Wedge((0,0),1,20,65,fc=cyan,alpha=.19));brand.plot([0,.83],[0,.56],c=cyan,lw=2.5);brand.scatter([.49,-.3],[.32,-.55],c=green,s=18);brand.axhline(0,c=cyan,alpha=.4,lw=.8);brand.axvline(0,c=cyan,alpha=.4,lw=.8)
        text(.16,.957,"RADARIX",white,42,True,glow=True);text(.17,.929,"KRİPTO RADAR PRO",cyan,14,True)
        text(.97,.967,"TEMSİLİ TEST" if demo else datetime.fromtimestamp(close/1000,TZ).strftime("%d.%m.%Y"),amber if demo else muted,13,True,"right")
        text(.97,.938,"SPOT  /  USDT",muted,13,True,"right")
        panel(.035,.873,.93,.043,cyan);text(.055,.895,s,white,26 if len(s)<=15 else 17,True)
        text(.945,.901,fmt(quote[0]) if quote else fmt(price),cyan,23,True,"right")
        text(.945,.881,"Son işlem" if quote else "15 dk kapanış",muted,10,False,"right")
        label,col=text_status(status);col=green if col==GREEN else red if col==RED else amber
        panel(.035,.815,.93,.044,col,"#0b251c" if col==green else "#211b19");text(.5,.843,label,col,17 if len(label)>24 else 23,True,"center",True)
        if live:text(.5,.824,f"Hızlı 5dk: %{live['move']*100:+.2f} • Hacim {live['volume']:.2f}x",white,11,True,"center")

        # Live tape panel: direct figure coordinates in the inserted gap.
        def lt(a,b,t,c=white,sz=13,bold=False,ha="left"):
            fig.text(a,b,t,color=c,fontsize=sz,weight="bold" if bold else "normal",ha=ha,va="center",zorder=10)
        fig.add_artist(FancyBboxPatch((.035,.709),.93,.158,boxstyle="round,pad=.003,rounding_size=.012",transform=fig.transFigure,facecolor="#082122",edgecolor=green,linewidth=2.3))
        lt(.055,.855,"CANLI İŞLEM NABZI",green,23,True)
        lt(.945,.855,"WebSocket • "+(q.fast.stamp(tape["time"])+" TSİ" if tape else "Veri yok"),muted,12,True,"right")
        lt(.055,.842,"Agresif alım / satım (USDT) • Mum ortalaması değil",muted,11)
        if tape:lt(.945,.842,"Son: "+fmt(tape["price"]),cyan,11,True,"right")
        for i,n in enumerate(TAPE_WINDOWS):
            y=.825-i*.028
            w=tape["windows"].get(n) if tape else None
            lt(.055,y,f"{n} sn",white,14,True)
            if not w:
                lt(.50,y,"Veri birikiyor / bağlantı yok",muted,14,False,"center")
                continue
            p=w["pct"];a=w["buy"];b=w["sell"]
            lt(.17,y,f"%{100*p:.1f}",green,17,True)
            lt(.62,y,f"%{100*(1-p):.1f}",red,17,True)
            fig.add_artist(Rectangle((.285,y-.005),.30*p,.009,transform=fig.transFigure,color=green,lw=0))
            fig.add_artist(Rectangle((.285+.30*p,y-.005),.30*(1-p),.009,transform=fig.transFigure,color=red,lw=0))
            lt(.29,y-.011,f"{a:,.0f} / {b:,.0f} USDT",muted,10)
            lt(.945,y,"ALICI GÜÇLÜ" if p>=.55 else "SATICI GÜÇLÜ" if p<=.45 else "DENGELİ",green if p>=.55 else red if p<=.45 else amber,13,True,"right")
        lt(.50,.717,"Alıcı/satıcı = işlemi başlatan taraf • Piyasa hareketi garantisi değil",muted,10,False,"center")

        # Candle chart + actual zones
        panel(.035,.505,.93,.296,cyan)
        text(.055,.785,"15 DK KAPALI MUM • ◆ SON İŞLEM",cyan,15,True)
        text(.945,.785,"Son işlem "+datetime.fromtimestamp(quote[1]/1000,TZ).strftime("%H:%M:%S") if quote else "Son işlem doğrulanamadı",muted,11,False,"right")
        text(.055,.772,"— — Destek",green,10,True);text(.20,.772,"— — Direnç",red,10,True)
        ax=axes(.09,.55,.78,.215);ax.set_facecolor("#07121f");candles=rows[-60:]
        ys=[r.l for r in candles]+[r.h for r in candles]+[x["support"],x["resistance"]]
        if quote:ys.append(quote[0]);ax.scatter([len(candles)-.1],[quote[0]],marker="D",color=cyan,s=45,zorder=9)
        for k,c,lab in (("upper",purple,"ÜST LİKİDİTE"),("lower",amber,"ALT LİKİDİTE")):
            z=levels[k]
            if z:
                lo,hi,_=z;ys.extend([lo,hi]);ax.axhspan(lo,hi,color=c,alpha=.22);ax.axhline((lo+hi)/2,color=c,lw=2.2,alpha=.85)
                ax.text(.015,(lo+hi)/2,lab+"  "+fmt((lo+hi)/2),transform=ax.get_yaxis_transform(),color=c,fontsize=10,weight="bold",va="center",bbox=dict(fc=bg,ec=c,pad=2,alpha=.9),zorder=9)
        for i,r in enumerate(candles):
            c=green if r.c>=r.o else red;ax.vlines(i,r.l,r.h,color=c,lw=1.1)
            ax.add_patch(Rectangle((i-.31,min(r.o,r.c)),.62,max(abs(r.c-r.o),price*.000025),color=c,lw=0))
        for k,c in (("support",green),("resistance",red)):
            ax.axhline(x[k],color=c,ls="--",lw=1.5)
        if pattern:
            pts=[(i-len(rows)+len(candles),v) for i,t,v in pattern["points"] if i>=len(rows)-len(candles)]
            if len(pts)>=2:ax.plot(*zip(*pts),c=cyan,ls=":",marker="o",ms=5,lw=2)
        if levels["sweep"]:
            i,v,lab=levels["sweep"];ax.scatter([i],[v],marker="D",color=amber,s=55,zorder=8)
        ax.set_xlim(-1,len(candles)+1);span=max(max(ys)-min(ys),price*.001);ax.set_ylim(min(ys)-span*.08,max(ys)+span*.08)
        ax.set_xticks([]);ax.yaxis.tick_right();ax.yaxis.set_major_formatter(FuncFormatter(lambda v,p:fmt(v)));ax.tick_params(colors=muted,labelsize=11);ax.grid(alpha=.18,color=cyan)
        for sp in ax.spines.values():sp.set_color("#19465a")
        vol=axes(.09,.522,.78,.02);vol.set_facecolor("#07121f");vol.bar(range(len(candles)),[r.v for r in candles],color=[green if r.c>=r.o else red for r in candles],width=.68);vol.set_xlim(-1,len(candles)+1);vol.axis("off")
        for a,k,c,arrow,heading in ((.035,"upper",purple,"↑","ÜST LİKİDİTE"),(.51,"lower",amber,"↓","ALT LİKİDİTE")):
            panel(a,.422,.455,.068,c);text(a+.04,.458,arrow,c,45,True,glow=True)
            text(a+.105,.474,heading,c,16,True);z=levels[k]
            text(a+.105,.451,fmt_zone(z),white,14 if z and len(fmt_zone(z))>18 else 18,True)
            text(a+.105,.433,((f"Uzaklık %{((z[0]+z[1])/2/(quote[0] if quote else price)-1)*100:+.2f} • "+("Tek tepe/dip" if z[2]==1 else f"{z[2]} seviye")) if z else "Süpürülmemiş seviye yok"),muted,10)
        text(.5,.410,"Tahmini stop bölgeleri • Gerçek likidasyon haritası değil",muted,12,False,"center")
        for a,k,c,heading,reac in ((.035,"support",green,"DESTEK TEPKİSİ",reactions[0]),(.51,"resistance",red,"DİRENÇTEN SATIŞ",reactions[1])):
            panel(a,.309,.455,.089,c);text(a+.22,.384,heading,c,17,True,"center");text(a+.22,.358,fmt(x[k]),white,25,True,"center")
            count,origin,dest,pct=reac;text(a+.22,.334,f"{pct:+.2f}%" if pct is not None else "Ölçüm yok",c,32 if pct is not None else 20,True,"center",True)
            text(a+.018,.317,(fmt(origin)+" → "+fmt(dest)) if dest is not None else "Tepki henüz tamamlanmadı",muted,10,True)
            text(a+.43,.317,f"{count} test",muted,10,True,"right")
        text(.5,.297,"Son testten sonraki 4 mumun hareketi • Olasılık değil",muted,12,False,"center")
        panel(.035,.111,.93,.172,cyan)
        text(.055,.270,"KİM GÜÇLÜ?  •  SPOT ALIM / SATIM",cyan,19,True)
        text(.945,.257,"Son kapanan mumlar  •  "+(datetime.fromtimestamp(flow_time/1000,TZ).strftime("%H:%M TSİ") if flow_time else "veri yok"),muted,10,False,"right")
        for i,(n,lbl) in enumerate(((1,"1 dk"),(5,"5 dk"),(15,"15 dk"),(30,"30 dk"),(60,"1 saat"),(240,"4 saat"))):
            y=.239-i*.022;p=(flows or {}).get(n)
            text(.055,y,lbl,white,15,True)
            if p is None:text(.35,y,"Veri doğrulanamadı",muted,13)
            else:
                text(.17,y,f"%{p*100:.1f}",green,13,True);bar(.28,y-.006,.34,p);text(.64,y,f"%{(1-p)*100:.1f}",red,13,True)
                text(.945,y,"ALICI GÜÇLÜ" if p>=.55 else "SATICI GÜÇLÜ" if p<=.45 else "DENGELİ",green if p>=.55 else red if p<=.45 else amber,13,True,"right")
        panel(.035,.049,.93,.049,purple);text(.055,.084,"VADELİ LONG / SHORT",purple,15,True);text(.945,.084,"Hesap oranı",muted,11,False,"right")
        if ratio:
            p=ratio[1];text(.055,.063,f"LONG %{p*100:.1f}",cyan,14,True);text(.945,.063,f"SHORT %{(1-p)*100:.1f}",red,14,True,"right");fill(.29,.058,.42*p,.010,cyan);fill(.29+.42*p,.058,.42*(1-p),.010,red)
        else:text(.5,.063,"Veri doğrulanamadı",muted,14,False,"center")
        text(.035,.033,"Formasyon: "+(pattern["name"]+" • "+("Teyit" if pattern["state"].startswith("Teyit") else "Aday") if pattern else "Belirgin aday yok"),cyan,14,True)
        text(.965,.033,f"Hacim {x['volume']:.2f}x • Birikim {x['acc']}/5",white,12,True,"right")
        text(.035,.019,"Süpürme: "+(levels["sweep"][2]+" @ "+fmt(levels["sweep"][1]) if levels["sweep"] else "Saptanmadı")+"  •  "+("Düşen trend kırıldı" if x.get("broken") else "Düşen trend kırılımı yok"),muted,11)
        text(.035,.006,("Eski mumda tuzak şüphesi" if x["fake"] or d["1h"]["fake"] else "Eski mumda tuzak saptanmadı")+" • Balina: doğrulanmış veri yok",muted,10)
        text(.965,.006,"Deneysel analiz • Kazanç garantisi yok",muted,10,False,"right")
        # Lower panel uses absolute coordinates, on the same rendered image.
        scale=21/25;py=.012*scale;ph=.166*scale
        for lw,alpha in [(9,.08),(4,.24),(1.8,.95)]:
            fig.add_artist(FancyBboxPatch((.035,py),.93,ph,boxstyle="round,pad=.003,rounding_size=.012",transform=fig.transFigure,facecolor="#101927" if lw==1.8 else "none",edgecolor=amber,alpha=alpha,linewidth=lw,zorder=0))
        def pt(a,b,t,c=white,sz=13,bold=False,ha="left"):
            fig.text(a,b*scale,t,color=c,fontsize=sz,weight="bold" if bold else "normal",ha=ha,va="center",zorder=10)
        pt(.055,.165,"PUMP RADARI",amber,24,True)
        msg="GEÇMİŞ VERİ YOK" if pump is None else "ERKEN UYARI ADAYI" if pump["alert"] else "TEYİT YOK"
        pt(.945,.165,msg,amber,16,True,"right")
        if pump is None:
            pt(.5,.095,"Geçmiş veriler doğrulanamadı.",muted,20,True,"center")
        else:
            pt(.055,.149,f"{pump['scope']} coin • {pump['total']} geçmiş pencere",muted,12,True)
            pt(.945,.149,f"{pump['matches']} benzer  |  {pump['wins']} yükselen / {pump['other']} diğer",white,12,True,"right")
            b=pump["best"]
            if b is not None:
                pt(.055,.133,"GEÇMİŞ YÜKSELİŞ ÖRNEĞİ",green,13,True)
                pt(.53,.133,"GÜNCEL 24 SAAT",cyan,13,True)
                aa=fig.add_axes([.077,.063*scale,.403,.060*scale],facecolor="#07121f")
                bb=fig.add_axes([.53,.063*scale,.41,.060*scale],facecolor="#07121f")
                series=b["shape"];future=b["future"];current=pump["shape"]
                aa.plot(range(len(series)),[100*v for v in series],color=amber,lw=2)
                aa.plot(range(len(series)-1,len(series)+len(future)),[100*v for v in [series[-1]]+future],color=green,lw=2.3)
                bb.plot(range(len(current)),[100*v for v in current],color=cyan,lw=2.5)
                ymax=max(series+future+current);ymin=min(series+future+current);pad=max(.003,(ymax-ymin)*.1)
                for a in (aa,bb):
                    a.set_ylim((ymin-pad)*100,(ymax+pad)*100);a.set_xlim(0,47);a.axvline(23,ls="--",color=muted,alpha=.4);a.set_xticks([]);a.yaxis.set_major_formatter(FuncFormatter(lambda v,pos:f"{v:g}%"));a.tick_params(colors=muted,labelsize=8);a.grid(alpha=.18)
                    for sp in a.spines.values():sp.set_color("#284354")
                pt(.055,.052,b["symbol"]+" • "+datetime.fromtimestamp(b["time"]/1000,TZ).strftime("%d.%m.%y %H:%M"),muted,11)
                pt(.945,.052,f"Benzerlik %{pump['score']:.0f}",amber,17,True,"right")
            else:
                pt(.5,.095,"Yükselişle sonuçlanan yeterince yakın örnek yok.",muted,14,True,"center")
            if pump["already_ran"]:pt(.5,.039,"Hareket başlamış olabilir • erken uyarı verilmedi",red,12,True,"center")
        pt(.5,.025,"24 saatte +%15 kapanış / önce −%5 olmadan • Deneysel karşılaştırma",muted,11,False,"center")
        pt(.5,.016,"Benzerlik kazanç olasılığı değildir.",amber,10,True,"center")
        buf=io.BytesIO();fig.savefig(buf,format="png",dpi=160,facecolor=bg);return buf.getvalue()
    finally:plt.close(fig)

# V8: additional closed-candle chart structures; geometry is heuristic.
def structures(rows):
    out=detect(rows)
    if len(rows)<40:return out
    n=len(rows);c=rows[-1].c;a=max(atr(rows),c*.0005);tol=max(.6*a,c*.002)
    pts=pivots(rows)
    def emit(name,side,upper,lower,shape):
        if upper-lower<tol or not lower>0 or not all(math.isfinite(z) for z in (upper,lower)):return
        if not lower-2*a<=c<=upper+2*a:return
        target=upper if side==1 else lower if side==-1 else None
        invalid=lower if side==1 else upper if side==-1 else None
        # A completed breakout must have two successive closes beyond a fixed boundary.
        state="Oluşum adayı"
        if target is not None and all(side*(r.c-target)>tol*.2 for r in rows[-2:]):
            if any(side*(r.c-target)<=tol*.2 for r in rows[-5:-2]):state="Teyit (iki kapanış)"
            else:return
        elif target is not None and side*(c-target)<-max(3*a,(upper-lower)*.9):return
        out.append(dict(name=name,side=side,state=state,level=target,invalid=invalid,points=shape))
    for span in (24,40,60):
        start=n-span
        window=[p for p in pts if p[0]>=start and p[0]<n-2]
        hi=[p for p in window if p[1]=="H"];lo=[p for p in window if p[1]=="L"]
        if len(hi)<3 or len(lo)<3:continue
        if min(hi[-1][0],lo[-1][0])<n-18:continue
        def fit(pp):
            xx=[z[0] for z in pp];yy=[z[2] for z in pp];mx=statistics.mean(xx);my=statistics.mean(yy)
            slope=sum((x-mx)*(y-my) for x,y in zip(xx,yy))/sum((x-mx)**2 for x in xx)
            intercept=my-slope*mx
            return slope,intercept,max(abs(y-(slope*x+intercept)) for x,y in zip(xx,yy))
        sh,bh,eh=fit(hi);sl,bl,el=fit(lo)
        if max(eh,el)>1.15*tol:continue
        u=sh*(n-1)+bh;l=sl*(n-1)+bl
        old_u=sh*start+bh;old_l=sl*start+bl
        width=u-l;old=old_u-old_l
        if width<=tol or old<=tol:continue
        dh=sh*span;dl=sl*span;flat=1.5*tol
        # Check prices mostly stay inside fitted structure before last two bars.
        interior=rows[start:n-2]
        if sum(r.h<=sh*i+bh+2*tol and r.l>=sl*i+bl-2*tol for i,r in enumerate(interior,start))/len(interior)<.85:continue
        if width<old*.8:
            if abs(dh)<=flat and dl>flat:name,side="Yükselen üçgen",1
            elif dh< -flat and abs(dl)<=flat:name,side="Alçalan üçgen",-1
            elif dh< -flat and dl>flat:name,side="Simetrik üçgen",0
            elif dh>flat and dl>dh+tol:name,side="Yükselen kama",-1
            elif dl< -flat and dh<dl-tol:name,side="Düşen kama",1
            else:continue
        elif abs(width-old)<=max(2*tol,old*.25):
            if abs(dh)<=flat and abs(dl)<=flat:name,side="Yatay dikdörtgen",0
            elif dh>flat and dl>flat:name,side="Yükselen kanal",0
            elif dh< -flat and dl< -flat:name,side="Düşen kanal",0
            else:continue
            if start>=10:
                impulse=rows[start].c-rows[start-10].c
                if abs(impulse)>max(4*a,old*2) and (impulse>0 and dh<0 and dl<0 or impulse<0 and dh>0 and dl>0):
                    name,side=("Boğa bayrağı",1) if impulse>0 else ("Ayı bayrağı",-1)
        else:continue
        emit(name,side,u,l,window)
    # Cup-and-handle, with mirror case. Rounded base and shallow pullback.
    for side in (1,-1):
        pp=[(i,t,v*side) for i,t,v in pts]
        rim_type="H" if side==1 else "L"
        opposite="L" if side==1 else "H"
        for k in range(len(pp)-3):
            i,t,left=pp[k]
            if t!=rim_type or n-i>85:continue
            for j in range(k+2,len(pp)-1):
                r,t2,right=pp[j]
                if t2!=rim_type or not 15<=r-i<=65 or not 4<=n-1-r<=18:continue
                if abs(left-right)>max(2*tol,c*.015):continue
                mid=[z for z in pp[k+1:j] if z[1]==opposite]
                if not mid:continue
                m,_,bottom=min(mid,key=lambda z:z[2])
                depth=min(left,right)-bottom
                if depth<max(4*a,c*.025) or not .25< (m-i)/(r-i)<.75:continue
                values=[side*x.c for x in rows[i:r+1]]
                # U-shaped: some time near base, not just a V-shaped spike.
                if sum(v<=bottom+.40*depth for v in values)<max(3,int(len(values)*.18)):continue
                handle=[z for z in pp[j+1:] if z[1]==opposite]
                if not handle:continue
                h,_,pull=min(handle,key=lambda z:z[2])
                if not .10*depth<=right-pull<=.55*depth or n-1-h>12:continue
                u=max(left,right);lower=pull
                if side==-1:u,lower=-lower,-u
                emit("Fincan-kulp" if side==1 else "Ters fincan-kulp",side,u,lower,[pts[k],(m,opposite,bottom*side),pts[j],(h,opposite,pull*side)])
    unique={}
    for p in out:
        old=unique.get(p["name"])
        if old is None or (p["state"].startswith("Teyit"),p["points"][-1][0])>(old["state"].startswith("Teyit"),old["points"][-1][0]):unique[p["name"]]=p
    return list(unique.values())

def daily_smas(raw,end):
    day=86400000
    if not isinstance(raw,list) or not raw or int(raw[-1][6])!=end:raise ValueError("Günlük kapanış eksik")
    if any(int(r[6])-int(r[0])!=day-1 for r in raw) or any(int(y[0])-int(x[0])!=day for x,y in zip(raw,raw[1:])):raise ValueError("Günlük mum aralığı")
    closes=[float(r[4]) for r in raw]
    if any(not math.isfinite(x) or x<=0 for x in closes):raise ValueError("Günlük fiyat geçersiz")
    return {n:statistics.mean(closes[-n:]) for n in (100,200) if len(closes)>=n}

def daily_trend(s):
    try:
        end=q.fast.ms()//86400000*86400000-1
        raw=q.fast.api("klines",symbol=s,interval="1d",limit=200,endTime=end)
        result=daily_smas(raw,end)
        if q.fast.ms()//86400000*86400000-1!=end:return {}
        return result
    except (OSError,ValueError,KeyError,TypeError,IndexError,RuntimeError):return {}

def pattern_scan(s,rows):
    result={"15 dk":structures(rows)}
    for tf,label in (("1h","1 saat"),("4h","4 saat")):
        try:
            bars,_=q.fast.fetch(s,tf,q.fast.ms())
            result[label]=structures(bars)
        except (OSError,ValueError,KeyError,TypeError,IndexError,RuntimeError):result[label]=None
    return result

def confluence(pump,tape,patterns,fake=False):
    # Distinct observations, not a calibrated score or trading instruction.
    hist=None if pump is None else bool(pump["alert"] and not pump["already_ran"])
    flow=None if not tape or not all(n in tape["windows"] for n in (5,15,60)) else tape_stage(tape)=="ALICI BASKISI ARTIYOR"
    available=[x for x in patterns.values() if x is not None]
    bullish=any(p["side"]==1 and p["state"].startswith("Teyit") for group in available for p in group)
    bearish=any(p["side"]==-1 and p["state"].startswith("Teyit") for group in available for p in group)
    pattern=True if bullish and not bearish else False if bearish or len(available)==3 else None
    checks=[("Geçmiş pump benzerliği",hist),("Saniyelik alım ivmesi",flow),("Yükseliş formasyonu teyidi",pattern),("Tuzak şüphesi saptanmadı",not fake)]
    state="SİNYAL UYUMU • İZLE" if all(v is True for _,v in checks) else "VERİ EKSİK" if any(v is None for _,v in checks) else "TEYİT BEKLENİYOR"
    return state,checks

def v8_panel(image,patterns,smas,ref,ref_label,pump,tape,fake):
    # Extend the approved design, leaving its original sections untouched.
    from PIL import Image
    base=Image.open(io.BytesIO(image)).convert("RGB")
    bg="#020b16";green="#29ff8a";red="#ff526c";cyan="#26e9ff";amber="#ffcf43";white="#f4fbff";muted="#b5c9d8"
    fig=plt.figure(figsize=(10,6.0),facecolor=bg)
    def text(x,y,t,c=white,sz=15,bold=False,ha="left"):
        fig.text(x,y,t,color=c,fontsize=sz,weight="bold" if bold else "normal",ha=ha,va="center")
    def panel(y,h,c):
        fig.add_artist(FancyBboxPatch((.035,y),.93,h,boxstyle="round,pad=.003,rounding_size=.012",transform=fig.transFigure,facecolor="#081a27",edgecolor=c,linewidth=2.2))
    try:
        panel(.65,.33,cyan);text(.06,.94,"FORMASYON RADARI",cyan,24,True)
        text(.94,.94,"Kapalı mumlar",muted,13,False,"right")
        for j,(tf,ps) in enumerate(patterns.items()):
            y=.865-j*.085
            text(.06,y,tf,white,16,True)
            labels=[] if not ps else sorted(ps,key=lambda a:a["state"].startswith("Teyit"),reverse=True)
            desc="Veri yok" if ps is None else "Belirgin aday yok" if not labels else " • ".join(x["name"]+(" ✓" if x["state"].startswith("Teyit") else " (aday)") for x in labels[:2])
            if len(labels)>2:desc+=f" +{len(labels)-2}"
            text(.23,y,desc,green if labels and labels[0]["state"].startswith("Teyit") else muted,14,True)
        text(.06,.669,"✓ iki kapanış kuralı • Aday, teyit değildir",muted,10)
        panel(.32,.30,amber);text(.06,.58,"100 / 200 GÜNLÜK ORTALAMA (SMA)",amber,21,True)
        text(.06,.53,"Referans: "+ref_label+" • "+fmt(ref),muted,12)
        for j,n in enumerate((100,200)):
            y=.47-j*.085;v=smas.get(n)
            text(.06,y,f"SMA {n}",white,17,True)
            if v is None or not ref:text(.26,y,"Yeterli doğrulanmış günlük veri yok",muted,14)
            else:
                change=(ref/v-1)*100
                text(.26,y,fmt(v),white,17,True);text(.94,y,f"{change:+.2f}%  "+("ÜSTÜNDE" if change>0 else "ALTINDA" if change<0 else "EŞİT"),green if change>0 else red if change<0 else amber,16,True,"right")
        text(.06,.34,"Günlük kapanış ortalamaları (UTC) • Trend bağlamı; tek başına AL/SAT değil",muted,10)
        panel(.015,.275,green);state,checks=confluence(pump,tape,patterns,fake)
        text(.06,.256,"RADARIX • ÇAPRAZ TEYİT",green,21,True)
        text(.94,.256,state,amber,12,True,"right")
        for j,(name,value) in enumerate(checks):
            y=.207-j*.045;text(.06,y,name,white,12)
            text(.94,y,"UYUMLU" if value is True else "UYUM YOK" if value is False else "VERİ YOK",green if value is True else red if value is False else amber,12,True,"right")
        text(.06,.033,"Deneysel kural • Kazanç olasılığı değildir • Otomatik emir yok",muted,10)
        buf=io.BytesIO();fig.savefig(buf,format="png",dpi=160,facecolor=bg)
        extra=Image.open(buf).convert("RGB")
        joined=Image.new("RGB",(base.width,base.height+extra.height),bg)
        joined.paste(base,(0,0));joined.paste(extra,(0,base.height))
        result=io.BytesIO();joined.save(result,format="PNG");return result.getvalue()
    finally:plt.close(fig);base.close()


def visual_report(s):
    fast=q.fast
    info=fast.api("exchangeInfo",symbol=s)
    if not any(v["symbol"]==s and v["status"]=="TRADING" and v["quoteAsset"]=="USDT" and v.get("isSpotTradingAllowed") is True for v in info["symbols"]):
        return q.say(s+" aktif Binance Spot USDT paritesi değil.")
    # Send a quick timestamped snapshot before slow historical enrichment.
    initial,*_=fast_snapshot(s)
    if initial:
        snap=tape_snapshot(s,fast.ms())
        q.say(s+" | "+fast_caption(initial)+"\n"+tape_text(s,snap))
    pump=pump_query(s)
    smas=daily_trend(s)
    extra=optional_5m(s)
    ratio=futures_ratio(s)
    context=v10_context(s)
    status,rows,d,close=fast.inspect(s)
    patterns=pattern_scan(s,rows)
    live,flows,flow_time,quote=fast_snapshot(s)
    fresh=quote is not None and close==fast.ms()//900000*900000 and abs(quote[0]/d["15m"]["c"]-1)<=fast.MAX_DRIFT and 0<=fast.ms()-quote[2]<=5000 and 0<=fast.ms()-quote[1]<=5000
    label=status if fresh else "YENİDEN KONTROL GEREKLİ"
    if live and live["state"]!="İZLEME":
        label=live["state"]
    elif label=="TUZAK ŞÜPHESİ":
        label="TUZAK ŞÜPHESİ / TEYİTSİZ"
    tape=tape_snapshot(s,fast.ms())
    image=render_report(s,rows,d,label,close,quote,ratio,extra,flows=flows,flow_time=flow_time,pump=pump,live=live,tape=tape)
    image=v8_panel(image,patterns,smas,quote[0] if fresh else d["15m"]["c"],"Son işlem" if fresh else "15 dk kapanış",pump,tape,d["15m"]["fake"] or d["1h"]["fake"])
    image=v10_panel(image,*context)
    caption=s+" | "+label+" (ölçüm anı)"
    caption+="\n15 dk kapanış: "+fmt(d["15m"]["c"])+" ("+fast.stamp(close)+" TSİ)"
    caption+="\n"+fast_caption(live)
    caption+="\n15 dk / 1 saat tuzak kuralı: "+("şüphe, teyit değil" if d["15m"]["fake"] or d["1h"]["fake"] else "saptanmadı")
    if not fresh:caption+="\nKapalı mum sinyali güncel AL/SAT olarak teyit edilmedi."
    caption+="\n"+pump_caption(pump)
    q.fast.e.send(image,caption[:1024])
    if any(ps and len(ps)>2 for ps in patterns.values()):
        detail=["Formasyon radarı • Tüm saptanan adaylar"]
        for tf,ps in patterns.items():
            detail.append(tf+": "+(", ".join(x["name"]+" ("+x["state"]+")" for x in ps) if ps else "Veri yok" if ps is None else "Belirgin aday yok"))
        q.say("\n".join(detail)[:3500])

# V9: market-wide abnormal executed spot trade monitor, independent of V8.
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit, parse_qs
from collections import OrderedDict
MARKET_LOCK=threading.Lock()
MARKET={}; MARKET_EXPECTED=set(); MARKET_NOTICE=OrderedDict()
MARKET_QUEUE=queue.Queue(maxsize=100); MARKET_RECENT=deque(maxlen=60)
NEWS_LOCK=threading.Lock()
NEWS_RECENT=deque(maxlen=30); NEWS_STATUS={}
MARKET_ENABLED=os.getenv("RADARIX_MARKET_RADAR")=="1"
NEWS_ENABLED=os.getenv("RADARIX_NEWS_RADAR")=="1"

def market_symbols(info):
    return sorted({x["symbol"] for x in info["symbols"] if x.get("status")=="TRADING" and x.get("quoteAsset")=="USDT" and x.get("isSpotTradingAllowed") is True and re.fullmatch(r"[A-Z0-9]{1,32}USDT",x["symbol"])})

class MarketFlow:
    def __init__(self):
        self.seq=None;self.start=0;self.last=0;self.bins=deque(maxlen=150);self.price=0
    def ingest(self,e,now):
        try:
            ts=int(e["T"]);seq=int(e["a"]);p=float(e["p"]);v=p*float(e["q"]);maker=e["m"]
            if e["e"]!="aggTrade" or type(maker) is not bool or not 0<=now-ts<=5000 or not all(math.isfinite(x) and x>0 for x in (p,v)):raise ValueError()
        except (ValueError,KeyError,TypeError,OverflowError):
            self.__init__();return None
        if self.seq is not None and seq<=self.seq:return None
        if self.seq is None or seq!=self.seq+1 or ts<self.last:
            self.__init__();self.start=ts
        self.seq=seq;self.last=ts;self.price=p;sec=ts//1000
        while self.bins and self.bins[0][0]<sec-130:self.bins.popleft()
        # Previous 120s excluding current 10s, avoid including the candidate in baseline.
        if not self.bins or self.bins[-1][0]!=sec:self.bins.append([sec,0.,0.,0])
        b=self.bins[-1];b[2 if maker else 1]+=v;b[3]+=1
        if ts-self.start<120000 or v<10000:return None
        old=[b for b in self.bins if sec-120<=b[0]<sec-9]
        count=sum(b[3] for b in old);total=sum(b[1]+b[2] for b in old)
        if count<30 or total<=0 or v<10*total/count:return None
        recent=[b for b in self.bins if b[0]>=sec-9]
        buy=sum(b[1] for b in recent);sell=sum(b[2] for b in recent)
        return {"symbol":e["s"],"ts":ts,"price":p,"value":v,"side":"SATIŞ" if maker else "ALIM","multiple":v/(total/count),"buy":buy,"sell":sell}

def market_ingest(e,now):
    s=e.get("s")
    with MARKET_LOCK:
        if s not in MARKET_EXPECTED:return
        hit=MARKET.setdefault(s,MarketFlow()).ingest(e,now)
        if not hit:return
        key=(s,hit["side"])
        if now-MARKET_NOTICE.get(key,0)<300000:return
        try:MARKET_QUEUE.put_nowait(hit)
        except queue.Full:return
        MARKET_NOTICE[key]=now;MARKET_NOTICE.move_to_end(key);MARKET_RECENT.append(hit)
        while len(MARKET_NOTICE)>4000:MARKET_NOTICE.popitem(last=False)

def market_shard(symbols,stop):
    from websockets.sync.client import connect
    url="wss://stream.binance.com:443/stream?streams="+"/".join(s.lower()+"@aggTrade" for s in symbols)
    delay=2
    while not stop.is_set():
        try:
            with connect(url,open_timeout=12,close_timeout=3,max_size=262144,max_queue=64) as ws:
                delay=2
                while not stop.is_set():
                    try:msg=json.loads(ws.recv(timeout=15))
                    except TimeoutError:continue
                    e=msg.get("data",{})
                    if e.get("e")=="serverShutdown":break
                    if e.get("e")=="aggTrade" and e.get("s") in symbols:market_ingest(e,q.fast.ms())
        except Exception as exc:print("Piyasa akışı kesildi: "+stream_error(exc),flush=True)
        finally:
            with MARKET_LOCK:
                for s in symbols:MARKET.pop(s,None)
        stop.wait(delay);delay=min(delay*2,60)

def market_supervisor():
    try:from websockets.sync.client import connect
    except ImportError:print("Piyasa radarı: websockets eksik.",flush=True);return
    active=[];stop=threading.Event();previous=[]
    while True:
        try:
            symbols=market_symbols(q.fast.api("exchangeInfo"))
            if not symbols:raise ValueError()
            if symbols!=previous or not all(t.is_alive() for t in active):
                stop.set()
                for t in active:t.join(timeout=35)
                if any(t.is_alive() for t in active):raise RuntimeError()
                with MARKET_LOCK:
                    MARKET.clear();MARKET_EXPECTED.clear();MARKET_EXPECTED.update(symbols)
                stop=threading.Event();active=[]
                for i in range(0,len(symbols),100):
                    t=threading.Thread(target=market_shard,args=(set(symbols[i:i+100]),stop),daemon=True);t.start();active.append(t);time.sleep(.25)
                previous=symbols
            time.sleep(900)
        except Exception:
            print("Piyasa sembol listesi doğrulanamadı.",flush=True)
            stop.set()
            with MARKET_LOCK:MARKET_EXPECTED.clear();MARKET.clear()
            previous=[];time.sleep(60)

def market_status():
    now=q.fast.ms()
    with MARKET_LOCK:
        expected=len(MARKET_EXPECTED); observed=sum(0<=now-x.last<=60000 for x in MARKET.values());fresh=sum(0<=now-x.last<=5000 and x.last-x.start>=120000 for x in MARKET.values())
        recent=[x for x in MARKET_RECENT if 0<=now-x["ts"]<=3600000][-5:][::-1]
    lines=f"Büyük işlem radarı: {'açık' if MARKET_ENABLED else 'kapalı'}\nSon 60 sn işlem gözlenen: {observed}/{expected} parite\nGüncel ve 120 sn geçmişi oluşan: {fresh}/{expected}\nİşlem görülmemesi veya veri eksiği, balina yok demek değildir."
    if recent:lines+="\nSon 1 saat • saptanan örnekler:\n"+"\n".join(f"{x['symbol']} | {x['side']} {x['value']:,.0f} USDT | {q.fast.stamp(x['ts'])}" for x in recent)
    return lines

def market_message(hit):
    b=hit["buy"];s=hit["sell"]
    return (f"RADARIX • BÜYÜK {hit['side']} İŞLEMİ\n{hit['symbol']} | {q.fast.stamp(hit['ts'])} TSİ\n"
        f"Gerçekleşen toplu işlem: {hit['value']:,.0f} USDT\nİşlem fiyatı: {fmt(hit['price'])}\n"
        f"Önceki ortalama toplu işlem büyüklüğünün {hit['multiple']:.1f} katı\nSon 10 saniye: Alıcı %{100*b/(b+s):.1f} / Satıcı %{100*s/(b+s):.1f}\n"
        "Binance Spot; balina kimliği veya gelecekteki fiyat doğrulanmış değildir.")

def event_card(title,subtitle,lines,accent="#2aff96"):
    from PIL import Image, ImageDraw, ImageFont
    import matplotlib
    import textwrap
    f=Path(matplotlib.get_data_path())/"fonts/ttf"
    regular=ImageFont.truetype(str(f/"DejaVuSans.ttf"),30)
    bold=ImageFont.truetype(str(f/"DejaVuSans-Bold.ttf"),42)
    small=ImageFont.truetype(str(f/"DejaVuSans.ttf"),23)
    wrap=[]
    for line in lines:
        wrap.extend(textwrap.wrap(line,44,break_long_words=True) or [""])
    height=295+len(wrap)*46
    im=Image.new("RGB",(960,height),"#06111e");d=ImageDraw.Draw(im)
    d.rounded_rectangle((20,20,940,height-20),radius=28,outline=accent,width=3,fill="#091b2a")
    d.text((50,42),"RADARIX",font=bold,fill="#26e9ff")
    d.text((50,110),title,font=regular,fill=accent)
    d.text((50,156),subtitle,font=small,fill="#b5c9d8")
    for i,line in enumerate(wrap):d.text((50,210+i*46),line,font=regular,fill="#f4fbff")
    d.text((50,height-60),"Deneysel uyarı • Kazanç garantisi yok",font=small,fill="#b5c9d8")
    buf=io.BytesIO();im.save(buf,format="PNG");return buf.getvalue()

def market_sender():
    while True:
        hit=MARKET_QUEUE.get()
        try:
            if 0<=q.fast.ms()-hit["ts"]<=15000:
                msg=market_message(hit);image=event_card("BÜYÜK "+hit["side"]+" İŞLEMİ",hit["symbol"]+" • "+q.fast.stamp(hit["ts"])+" TSİ",msg.splitlines()[2:], "#2aff96" if hit["side"]=="ALIM" else "#ff526c")
                if 0<=q.fast.ms()-hit["ts"]<=15000:q.fast.e.send(image,msg[:1024])
        except (Exception,SystemExit):print("Büyük işlem bildirimi gönderilemedi.",flush=True)
        finally:MARKET_QUEUE.task_done()
        time.sleep(3)

# Public source page watch. A new observed link is not proof of its publication time.
NEWS_SOURCES=(
    ("Binance","https://www.binance.com/en/support/announcement/"),
    ("Upbit","https://upbit.com/service_center/notice"),
    ("Bithumb","https://feed.bithumb.com/notice"),
    ("Coinbase Blog","https://www.coinbase.com/blog"),
)
def category(title):
    t=title.casefold()
    rules=[
        ("DELIST / RİSK",r"delist|monitoring tag|trading support termination|거래지원 종료|거래 종료|유의종목|거래 유의"),
        ("TOKEN YAKIMI",r"\btoken burn\b|\bburns?\b|\btoken burning\b|토큰 소각"),
        ("TOKEN GERİ ALIMI",r"buyback|buy-back|repurchase|바이백"),
        ("KİLİT AÇILIMI",r"token unlock|vesting|unlock schedule|락업"),
        ("LİSTELEME DUYURUSU ADAYI",r"will list\b|new (spot )?listing|new trading pair|trading support (for|addition)|신규\s*거래\s*지원|거래지원 추가|마켓 추가"),
        ("ORTAKLIK / YATIRIM",r"partnership|strategic investment|funding round|partners with|파트너십"),
        ("AĞ GÜNCELLEMESİ",r"mainnet|network upgrade|hard fork|메인넷"),
    ]
    return next((name for name,pat in rules if re.search(pat,t)),None)

def official_article(source,url):
    u=urlsplit(url);host=u.hostname or "";p=u.path.rstrip("/")
    if u.scheme!="https" or u.username or u.password or u.port not in (None,443):return False
    if source=="Binance":return host in ("www.binance.com","binance.com") and bool(re.search(r"/support/announcement/(?:detail/[^/]+|[^/]+-[0-9a-f]{16,})$",p))
    if source=="Upbit":return host in ("upbit.com","www.upbit.com") and p=="/service_center/notice" and bool(parse_qs(u.query).get("id"))
    if source=="Bithumb":return host=="feed.bithumb.com" and bool(re.fullmatch(r"/notice/\d+",p))
    if source=="Coinbase Blog":return host=="www.coinbase.com" and bool(re.fullmatch(r"/(?:[a-z]{2}-[a-z]{2}/)?blog/[^/]+",p))
    return False

class NewsLinks(HTMLParser):
    def __init__(self,source,base):
        super().__init__(convert_charrefs=True);self.source=source;self.base=base;self.link=None;self.words=[];self.entries={}
    def handle_starttag(self,tag,attrs):
        if tag=="a":
            self.link=urljoin(self.base,dict(attrs).get("href",""));self.words=[]
    def handle_data(self,data):
        if self.link:self.words.append(data)
    def handle_endtag(self,tag):
        if tag=="a" and self.link:
            title=" ".join(" ".join(self.words).split())[:400]
            if len(title)>=12 and official_article(self.source,self.link):
                u=urlsplit(self.link)
                canonical=u._replace(query=("id="+parse_qs(u.query)["id"][0]) if self.source=="Upbit" else "",fragment="").geturl()
                if len(title)>len(self.entries.get(canonical,"")):self.entries[canonical]=title
            self.link=None;self.words=[]

def news_fetch(source,url):
    with urlopen(Request(url,headers={"User-Agent":"Radarix announcement monitor/1.0","Accept":"text/html"}),timeout=15) as f:
        if urlsplit(f.geturl()).hostname not in {urlsplit(url).hostname,"www.upbit.com","upbit.com"}:raise ValueError()
        body=f.read(8*1024*1024+1)
        if len(body)>8*1024*1024:raise ValueError()
    p=NewsLinks(source,url);p.feed(body.decode("utf-8","replace"))
    if not p.entries:raise ValueError("Duyuru bağlantısı bulunamadı")
    return p.entries

def news_delta(entries,known):
    # First successful fetch seeds history; subsequent observations are candidates.
    new=[] if known is None else [(url,title,category(title)) for url,title in entries.items() if url not in known and category(title)]
    return new,set(entries) if known is None else known|set(entries)

def news_status():
    with NEWS_LOCK:
        lines=["Haber radarı: "+("açık" if NEWS_ENABLED else "kapalı")]+[name+": "+NEWS_STATUS.get(name,"henüz doğrulanmadı") for name,_ in NEWS_SOURCES]
        for source,url,title,kind in list(NEWS_RECENT)[-5:][::-1]:
            lines.append(f"{kind} • {source}\n{title}\n{url}")
    return "\n".join(lines)

def news_monitor():
    known={}
    while True:
        for source,url in NEWS_SOURCES:
            try:
                items=news_fetch(source,url);new,keys=news_delta(items,known.get(source));known[source]=keys
                with NEWS_LOCK:NEWS_STATUS[source]=f"sayfa okundu ({len(items)} bağlantı; {q.fast.stamp(q.fast.ms())} TSİ)"
                for link,title,kind in new[:10]:
                    with NEWS_LOCK:NEWS_RECENT.append((source,link,title,kind))
                    try:
                        msg=f"RADARIX • {kind}\nKaynak: {source}\n{title}\n{link}\nİlk görülme: {q.fast.stamp(q.fast.ms())} TSİ. Yayın zamanı ve haber etkisi ayrıca doğrulanmalıdır."
                        image=event_card(kind,source+" • İlk görülme "+q.fast.stamp(q.fast.ms())+" TSİ",[title,"Başlık eşleşmesi; yayın tarihi ve haber etkisi ayrıca doğrulanmalı."],"#ffcf43")
                        q.fast.e.send(image,msg[:1024])
                    except (Exception,SystemExit):print("Haber gönderilemedi.",flush=True)
                    time.sleep(2)
            except Exception:
                with NEWS_LOCK:NEWS_STATUS[source]="veri doğrulanamadı"
        time.sleep(120)


# V10: read-only context adapters. No exchange trading keys are used.
from urllib.request import build_opener, HTTPRedirectHandler
from urllib.error import HTTPError
from concurrent.futures import ThreadPoolExecutor
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
V10_BLOCK={};V10_CACHE={};V10_LOCK=threading.Lock()
def read_context(provider,path,params=None):
    hosts={"binance":"https://fapi.binance.com","gecko":"https://api.coingecko.com/api/v3","glass":"https://open-api-v4.coinglass.com"}
    headers={"User-Agent":"Radarix-context/1.0","Accept":"application/json"}
    if provider=="gecko":
        key=os.getenv("COINGECKO_DEMO_API_KEY","")
        if not key:raise ValueError("API anahtarı yok")
        headers["x-cg-demo-api-key"]=key
    if provider=="glass":
        key=os.getenv("COINGLASS_API_KEY","")
        if not key:raise ValueError("API anahtarı yok")
        headers["CG-API-KEY"]=key
    with V10_LOCK:
        if time.monotonic()<V10_BLOCK.get(provider,0):raise RuntimeError("İstek limiti")
    try:
        url=hosts[provider]+path+("?" + urlencode(params) if params else "")
        with build_opener(NoRedirect()).open(Request(url,headers=headers),timeout=6) as f:
            raw=f.read(12*1024*1024+1)
        if len(raw)>12*1024*1024:raise ValueError()
        return json.loads(raw)
    except HTTPError as ex:
        if ex.code in (401,403,418,429,451):
            with V10_LOCK:V10_BLOCK[provider]=time.monotonic()+300
        raise RuntimeError("Kaynak isteği reddetti") from None

def num(v,positive=False,nonnegative=False):
    try:
        if isinstance(v,bool) or v is None:return None
        x=float(v)
        if not math.isfinite(x) or (positive and x<=0) or (nonnegative and x<0):return None
        return x
    except (ValueError,TypeError,OverflowError):return None

def iso_ms(v):
    try:
        d=datetime.fromisoformat(str(v).replace("Z","+00:00"))
        return int(d.timestamp()*1000) if d.tzinfo else None
    except (ValueError,TypeError,OverflowError):return None

def within(ts,now,limit):
    return ts is not None and 0<=now-ts<=limit

def parse_oi(raw,s,now):
    by={}
    for x in raw:
        try:
            t=int(x["timestamp"]);v=num(x["sumOpenInterest"],positive=True);n=num(x["sumOpenInterestValue"],nonnegative=True)
            if x["symbol"]==s and v is not None and n is not None and t<=now:by[t]=(v,n)
        except (KeyError,ValueError,TypeError):continue
    if not by:return {}
    t=max(by)
    if not within(t,now,1200000):return {}
    out={"oi":by[t][0],"oi_value":by[t][1],"oi_time":t}
    for h in (1,4,24):
        prev=by.get(t-h*3600000)
        if prev:out["oi_"+str(h)]=(by[t][0]/prev[0]-1)*100
    return out

def parse_funding(raw,s,now):
    try:
        ts=int(raw["time"]);rate=num(raw["lastFundingRate"]);p=num(raw["markPrice"],positive=True);idx=num(raw["indexPrice"],positive=True)
        if raw["symbol"]!=s or not within(ts,now,120000) or rate is None or p is None or idx is None:return {}
        return {"funding":rate*100,"basis":(p/idx-1)*100,"mark":p,"funding_time":ts}
    except (KeyError,TypeError,ValueError):return {}

def futures_context(s):
    out={}
    for path,params,parse in [
        ("/futures/data/openInterestHist",{"symbol":s,"period":"5m","limit":289},parse_oi),
        ("/fapi/v1/premiumIndex",{"symbol":s},parse_funding)]:
        try:out.update(parse(read_context("binance",path,params),s,q.fast.ms()))
        except (Exception,SystemExit):pass
    return out

def gecko_ticker_match(items,coin,s,now):
    return any(isinstance(i,dict) and i.get("coin_id")==coin and i.get("base")==s[:-4] and i.get("target")=="USDT" and i.get("target_coin_id")=="tether" and i.get("market",{}).get("identifier")=="binance" and i.get("is_stale") is False and i.get("is_anomaly") is False and within(iso_ms(i.get("last_fetch_at")),now,3600000) for i in items)

def gecko_parse(data,coin,s,now):
    if data.get("id")!=coin or str(data.get("symbol","")).upper()!=s[:-4]:raise ValueError()
    m=data["market_data"];ts=iso_ms(m.get("last_updated") or data.get("last_updated"))
    if not within(ts,now,3600000):raise ValueError("Eski temel veri")
    def usd(k):return num((m.get(k) or {}).get("usd"),nonnegative=True)
    cap=usd("market_cap");vol=usd("total_volume");circ=num(m.get("circulating_supply"),nonnegative=True);tot=num(m.get("total_supply"),positive=True);maximum=num(m.get("max_supply"),positive=True)
    return {"id":coin,"name":str(data.get("name",coin))[:60],"rank":num(data.get("market_cap_rank"),positive=True),"time":ts,"cap":cap,"volume":vol,"fdv":usd("fully_diluted_valuation"),"ath":usd("ath"),"ath_change":num((m.get("ath_change_percentage") or {}).get("usd")),"circ":circ,"total":tot,"max":maximum,"circ_pct":100*circ/tot if circ is not None and tot and circ<=tot else None,"vol_pct":100*vol/cap if vol is not None and cap else None,"categories":[str(x)[:64] for x in (data.get("categories") or []) if isinstance(x,str)][:20]}

def gecko_context(s):
    if not os.getenv("COINGECKO_DEMO_API_KEY"):return {"status":"Demo API anahtarı gerekli"}
    try:
        with V10_LOCK:cached=V10_CACHE.get(("gecko",s))
        if cached and within(cached.get("time"),q.fast.ms(),300000):return cached
        # Search exact ticker, then prove the Binance spot USDT listing matches coin ID.
        found=read_context("gecko","/search",{"query":s[:-4]})
        ids=list(dict.fromkeys(x["id"] for x in found["coins"] if str(x.get("symbol","")).upper()==s[:-4] and re.fullmatch(r"[a-z0-9-]{1,100}",x.get("id",""))))
        if not 1<=len(ids)<=5:return {"status":"Coin kimliği belirsiz / eşleme gerekli"}
        matches=[]
        for coin in ids:
            raw=read_context("gecko","/coins/"+coin+"/tickers",{"exchange_ids":"binance","page":1})
            tickers=raw["tickers"]
            if gecko_ticker_match(tickers,coin,s,q.fast.ms()):matches.append(coin)
            elif len(tickers)>=100:return {"status":"Coin eşlemesi tamamlanamadı"}
        if len(matches)!=1:return {"status":"Binance paritesi tekil eşleşmedi"}
        coin=matches[0]
        data=read_context("gecko","/coins/"+coin,{"localization":"false","tickers":"false","market_data":"true","sparkline":"false"})
        parsed=gecko_parse(data,coin,s,q.fast.ms());parsed["status"]="Eşleme doğrulandı"
        with V10_LOCK:
            if len(V10_CACHE)>=300:V10_CACHE.clear()
            V10_CACHE[("gecko",s)]=parsed
        return parsed
    except (Exception,SystemExit):return {"status":"Veri / kaynak doğrulanamadı"}

def glass_parse(raw,s,now):
    if str(raw.get("code"))!="0":raise ValueError()
    rows=[x for x in raw["data"] if x.get("exchange_name")=="Binance" and x.get("instrument_id")==s and x.get("symbol")==s[:-4]+"/USDT"]
    if len(rows)!=1:raise ValueError()
    x=rows[0]
    return {"observed":now,"long_liq":num(x.get("long_liquidation_usd_24h"),nonnegative=True),"short_liq":num(x.get("short_liquidation_usd_24h"),nonnegative=True),"long_vol":num(x.get("long_volume_usd"),nonnegative=True),"short_vol":num(x.get("short_volume_usd"),nonnegative=True)}

def heat_parse(raw,now):
    if str(raw.get("code"))!="0":raise ValueError()
    d=raw["data"];ts=int(d["update_time"])
    if not within(ts,now,900000):raise ValueError()
    prices=[num(x,positive=True) for x in d["y_axis"]];candles=d["price_candlesticks"];points=d["liquidation_leverage_data"]
    if not prices or len(prices)>2000 or any(p is None for p in prices) or len(set(prices))!=len(prices) or not candles or len(candles)>5000 or len(points)>400000:raise ValueError()
    last=num(candles[-1][4],positive=True)
    if last is None or not within(int(candles[-1][0])*1000,now,1800000):raise ValueError()
    # Only the most recent time column, not a sum of historical/model intensities.
    cur={}
    for i,j,v in points:
        if type(i) is not int or type(j) is not int or not 0<=i<len(candles) or not 0<=j<len(prices):raise ValueError()
        z=num(v,nonnegative=True)
        if z is None:raise ValueError()
        if i==len(candles)-1:
            if j in cur:raise ValueError()
            if z>0:cur[j]=z
    levels=[(prices[j],v) for j,v in cur.items()]
    return {"time":ts,"reference":last,"upper":sorted(((p,v) for p,v in levels if p>last),key=lambda z:-z[1])[:3],"lower":sorted(((p,v) for p,v in levels if p<last),key=lambda z:-z[1])[:3]}

def glass_context(s):
    if not os.getenv("COINGLASS_API_KEY"):return {"status":"API anahtarı / abonelik gerekli"}
    out={"status":"Veri doğrulanamadı"}
    try:
        raw=read_context("glass","/api/futures/pairs-markets",{"symbol":s[:-4]})
        out.update(glass_parse(raw,s,q.fast.ms()));out["status"]="Yanıt alındı • yayın zamanı belirtilmiyor"
    except (Exception,SystemExit):pass
    if os.getenv("RADARIX_GLASS_HEATMAP")=="1":
        try:out["heat"]=heat_parse(read_context("glass","/api/futures/liquidation/heatmap/model1",{"exchange":"Binance","symbol":s,"range":"12h"}),q.fast.ms())
        except (Exception,SystemExit):out["heat_status"]="Harita erişimi / veri doğrulanamadı"
    else:out["heat_status"]="Harita kapalı (isteğe bağlı plan)"
    return out

def v10_context(s):
    # Fetch independent providers concurrently to avoid delaying the next live snapshot.
    with ThreadPoolExecutor(max_workers=3) as pool:
        a=pool.submit(futures_context,s);b=pool.submit(gecko_context,s);c=pool.submit(glass_context,s)
        return a.result(),b.result(),c.result()

def compact(v,unit=""):
    if v is None:return "Veri yok"
    for n,suffix in [(1e12,"T"),(1e9,"B"),(1e6,"M"),(1e3,"K")]:
        if abs(v)>=n:return f"{v/n:,.2f}{suffix} {unit}".strip()
    return f"{v:,.2f} {unit}".strip()

def pct(v,signed=False):
    return "Veri yok" if v is None else (f"%{v:+.2f}" if signed else f"%{v:.2f}")

def six_rules(g):
    cat=g.get("categories",[])
    cat_ok=any(re.search(r"artificial intelligence|\bai\b|meme|real.world asset|\brwa\b|decentralized finance|\bdefi\b",x,re.I) for x in cat) if cat else None
    return [("Büyük boğa görmemiş",None),("Piyasa değeri ≤ 100M USD",g["cap"]<=100e6 if g.get("cap") is not None else None),("AI / Meme / RWA / DeFi",cat_ok),("Hacim / değer ≥ %10",g["vol_pct"]>=10 if g.get("vol_pct") is not None else None),("Dolaşım / toplam arz ≥ %50",g["circ_pct"]>=50 if g.get("circ_pct") is not None else None),("Güçlü ekip / kurumsal destek",None)]

def v10_panel(image,f,g,c,now=None,demo=False):
    from PIL import Image, ImageDraw,ImageFont
    import matplotlib
    now=q.fast.ms() if now is None else now
    old=Image.open(io.BytesIO(image)).convert("RGB");w=old.width
    if w!=1600:raise ValueError("Görsel genişliği")
    bg="#020b16";panel="#081a27";white="#f4fbff";muted="#b5c9d8";cyan="#26e9ff";green="#29ff8a";amber="#ffcf43";red="#ff526c"
    im=Image.new("RGB",(1600,1640),bg);d=ImageDraw.Draw(im);fp=Path(matplotlib.get_data_path())/"fonts/ttf"
    def txt(x,y,t,color=white,size=30,bold=False,maxwidth=1440):
        font=ImageFont.truetype(str(fp/("DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf")),size)
        t=str(t)
        while d.textlength(t,font=font)>maxwidth and len(t)>4:t=t[:-4]+"…"
        d.text((x,y),t,font=font,fill=color)
    def box(x,y,x2,y2,color):d.rounded_rectangle((x,y,x2,y2),radius=23,fill=panel,outline=color,width=3)
    def row(x,y,label,value,color=white):
        txt(x,y,label,muted,24,maxwidth=335);txt(x+350,y,value,color,28,True,maxwidth=320)
    txt(50,22,"RADARIX • TEMEL VE VADELİ PİYASA",cyan,42,True)
    if demo:txt(1190,30,"TEMSİLİ VERİ",amber,27,True,maxwidth=350)
    box(48,90,785,690,cyan);box(815,90,1552,690,green)
    txt(75,114,"TEMEL ANALİZ • CoinGecko",cyan,30,True)
    txt(75,160,g.get("status","Veri yok"),muted,23,maxwidth=680)
    valid=within(g.get("time"),now,3600000)
    if valid:
        txt(75,190,g["name"]+" • "+q.fast.stamp(g["time"])+" TSİ",white,24,True,maxwidth=680)
    gg=g if valid else {}
    for i,(name,v) in enumerate([("Piyasa değeri",compact(gg.get("cap"),"USD")),("FDV",compact(gg.get("fdv"),"USD")),("24s hacim",compact(gg.get("volume"),"USD")),("Hacim / piyasa değeri",pct(gg.get("vol_pct"))),("Dolaşım / toplam arz",pct(gg.get("circ_pct"))),("Dolaşımdaki arz",compact(gg.get("circ"))),("Toplam / azami arz",compact(gg.get("total"))+" / "+compact(gg.get("max"))),("Piyasa sırası",str(int(gg["rank"])) if gg.get("rank") else "Veri yok"),("Zirveden değişim",pct(gg.get("ath_change"),True)),("Tarihî zirve",fmt(gg["ath"])+" USD" if gg.get("ath") is not None else "Veri yok")]):row(75,235+i*42,name,v)
    txt(75,655,"Kategori: "+(", ".join(gg.get("categories",[])[:3]) or "Veri yok"),muted,21,maxwidth=680)
    txt(842,114,"VADELİ • Binance USD-M",green,30,True)
    of=f if within(f.get("oi_time"),now,1200000) else {};ff=f if within(f.get("funding_time"),now,120000) else {}
    txt(842,160,"OI: "+(q.fast.stamp(of["oi_time"])+" TSİ" if of else "Veri yok")+" • Funding: "+(q.fast.stamp(ff["funding_time"]) if ff else "Yok"),muted,22,maxwidth=680)
    for i,(name,v) in enumerate([("Açık pozisyon değeri",compact(of.get("oi_value"),"USDT")),("Açık pozisyon adedi",compact(of.get("oi"))),("OI değişimi 1 saat",pct(of.get("oi_1"),True)),("OI değişimi 4 saat",pct(of.get("oi_4"),True)),("OI değişimi 24 saat",pct(of.get("oi_24"),True)),("Son funding oranı",pct(ff.get("funding"),True)),("Mark / endeks farkı",pct(ff.get("basis"),True))]):row(842,210+i*55,name,v)
    txt(842,630,"OI değişimi adet bazlıdır; yönü tek başına göstermez.",muted,20,maxwidth=680)
    box(48,710,1552,890,amber)
    txt(75,730,"GERÇEKLEŞEN LİKİDASYON • CoinGlass / Binance",amber,29,True)
    txt(75,776,c.get("status","Veri yok"),muted,21,maxwidth=1440)
    cv=c if within(c.get("observed"),now,300000) else {}
    txt(75,829,"24s LONG: "+compact(cv.get("long_liq"),"USD"),red,30,True,maxwidth=700)
    txt(820,829,"24s SHORT: "+compact(cv.get("short_liq"),"USD"),green,30,True,maxwidth=700)
    box(48,910,1552,1320,cyan)
    txt(75,930,"LİKİDASYON BÖLGELERİ • CoinGlass Model 1",cyan,31,True)
    heat=c.get("heat")
    if heat and within(heat.get("time"),now,900000):
        txt(75,980,"Son model dilimi • Referans: "+fmt(heat["reference"])+" • "+q.fast.stamp(heat["time"])+" TSİ",muted,24)
        allv=[v for k in ("upper","lower") for _,v in heat[k]]
        mx=max(allv,default=1)
        for k,x,col,label in [("upper",75,green,"ÜST • SHORT bölgeleri"),("lower",825,red,"ALT • LONG bölgeleri")]:
            txt(x,1035,label,col,28,True,maxwidth=700)
            for i,(p,v) in enumerate(heat[k]):
                y=1090+i*57
                txt(x,y,fmt(p)+" ("+pct((p/heat["reference"]-1)*100,True)+")",white,25,maxwidth=350)
                d.rounded_rectangle((x+365,y+7,x+680,y+29),radius=10,fill="#182d3c")
                d.rounded_rectangle((x+365,y+7,x+365+max(1,315*v/mx),y+29),radius=5,fill=col)
            if not heat[k]:txt(x,1090,"Modelde belirgin veri yok",muted,25)
        txt(75,1275,"Çubuklar göreli model yoğunluğudur; gerçekleşmiş tutar veya USD değildir.",muted,22)
    else:txt(75,1015,c.get("heat_status","API anahtarı / uygun plan gerekli"),muted,28)
    box(48,1340,1552,1565,amber)
    txt(75,1360,"KORAY • 6 KRİTER FİLTRESİ",amber,30,True)
    for i,(name,val) in enumerate(six_rules(gg)):
        x=75+750*(i%2);y=1410+45*(i//2)
        txt(x,y,name,white,23,maxwidth=505)
        txt(x+515,y,"UYUMLU" if val is True else "UYUM YOK" if val is False else "BELİRSİZ",green if val is True else red if val is False else amber,23,True,maxwidth=185)
    txt(75,1590,"Eksik veri ≠ sıfır • Kilit açılımı ayrıca doğrulanmalı • Otomatik işlem yok",muted,23)
    joined=Image.new("RGB",(1600,old.height+im.height),bg);joined.paste(old);joined.paste(im,(0,old.height));buf=io.BytesIO();joined.save(buf,format="PNG");old.close();return buf.getvalue()

q_original_symbol=q.symbol
q.symbol=norm_symbol
q.report=visual_report

secret = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
enabled = os.getenv("RADARIX_ENABLE_WEBHOOK") == "1"
ready = bool(q.TOKEN and q.CHAT and re.fullmatch(r"[A-Za-z0-9_-]{32,256}", secret))
telegram_verified = threading.Event()
jobs = queue.Queue(maxsize=4)
seen = deque(maxlen=1024)
lock = threading.Lock()

def worker():
    while True:
        msg = jobs.get()
        try:
            command=msg.strip().casefold().lstrip("/").split("@")[0]
            if command in ("radar","balina","haber"):
                q.say((market_status()+"\n\n"+news_status()) if command=="radar" else market_status() if command=="balina" else news_status());continue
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
        if not enabled or not ready or not telegram_verified.is_set():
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
            if chat["type"] != "private" or str(chat["id"]) != q.CHAT:
                print("Telegram mesajı geldi; izinli özel sohbet ile eşleşmedi.",flush=True)
                return self.reply(200)
            if (not isinstance(uid, int) or not isinstance(msg, str)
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
        return False
    base = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
    if base != "https://radarix-v10-test.onrender.com":
        print("Test Render adresi doğrulanamadı; webhook değiştirilmedi.", flush=True)
        return False
    url=base+"/telegram"
    expected="radarixv10koraytestbot"
    for attempt,wait in enumerate((3,5,10,20,40),1):
        time.sleep(wait)
        phase="getMe"
        try:
            bot=q.api("getMe")
            if not isinstance(bot,dict) or str(bot.get("username","")).casefold()!=expected:
                print("Token test botuna ait değil; başka bot korunuyor.",flush=True)
                return False
            phase="getWebhookInfo"
            old=q.api("getWebhookInfo").get("url","")
            if old and old!=url:
                print("Başka webhook aktif; değiştirilmedi.",flush=True)
                return False
            phase="setWebhook"
            if q.api("setWebhook",url=url,secret_token=secret,
                     allowed_updates=["message"],max_connections=1,
                     drop_pending_updates=False) is not True:
                raise RuntimeError("Telegram API reddetti")
            telegram_verified.set()
            print("Radarix webhook hazır.",flush=True)
            return True
        except (Exception,SystemExit) as exc:
            safe=re.fullmatch(r"Telegram HTTP ([0-9]{3})",str(exc))
            code=int(safe.group(1)) if safe else None
            print(f"Telegram {phase}: "+(f"HTTP {code}" if code else type(exc).__name__)+f" (deneme {attempt}/5)",flush=True)
            if code in (401,404,403) and phase=="getMe":
                print("Test bot tokenı doğrulanamadı.",flush=True)
                return False
    print("Webhook kurulamadı; deneme sınırı doldu.",flush=True)
    return False

def start_test_connections():
    if not register():
        return
    if os.getenv("RADARIX_FAST_MONITOR")=="1":
        threading.Thread(target=fast_monitor,daemon=True).start()
    if os.getenv("RADARIX_LIVE_TAPE")=="1":
        for target in (tape_connection,tape_evaluate,tape_send):
            threading.Thread(target=target,daemon=True).start()
    if MARKET_ENABLED:
        for target in (market_supervisor,market_sender):
            threading.Thread(target=target,daemon=True).start()
    if NEWS_ENABLED:
        threading.Thread(target=news_monitor,daemon=True).start()

if __name__ == "__main__" and "--pump-scan" in sys.argv:
    if not q.TOKEN or not q.CHAT:raise SystemExit("Telegram secrets eksik")
    pump_auto()
elif __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", int(os.getenv("PORT", "10000"))), Handler)
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=start_test_connections, daemon=True).start()
    print("Radarix test sunucusu hazır.", flush=True)
    server.serve_forever()
