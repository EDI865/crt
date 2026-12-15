import os, json, smtplib, datetime as dt
from email.message import EmailMessage
import pandas as pd
import yfinance as yf
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle

# Mercado -> símbolo de Yahoo Finance (futuros para oro e índices, que siguen de cerca al CFD)
MARKETS = {"XAUUSD": "GC=F", "BTCUSD": "BTC-USD", "EURUSD": "EURUSD=X", "SP500": "ES=F", "NAS100": "NQ=F", "JP225": "NKD=F"}
TF_MIN = {"15m": 15, "1h": 60, "4h": 240}
MAX_AGE = {"15m": 30, "1h": 120, "4h": 480}   # minutos: ignora velas cerradas hace más tiempo
SHOW = 32                                      # velas que se dibujan
OUT = "charts"
os.makedirs(OUT, exist_ok=True)

user, pwd, to = os.environ["GMAIL_USER"], os.environ["GMAIL_APP_PASSWORD"], os.environ["MAIL_TO"]
if os.environ.get("TEST") == "true":   # prueba de correo: se activa desde GitHub (Run workflow > prueba)
    srv = smtplib.SMTP_SSL("smtp.gmail.com", 465)
    srv.login(user, pwd)
    m = EmailMessage()
    m["Subject"], m["From"], m["To"] = "Prueba: alertas CRT funcionando", user, to
    m.set_content("Si recibes este correo, la configuración está bien. Las alertas CRT llegarán a este correo.")
    srv.send_message(m); srv.quit()
    print("Correo de prueba enviado")
    raise SystemExit
sent = json.load(open("sent.json")) if os.path.exists("sent.json") else []
now = pd.Timestamp.now(tz="UTC")
signals = []

for name, ticker in MARKETS.items():
    try:
        d15 = yf.Ticker(ticker).history(period="5d", interval="15m")
        d1h = yf.Ticker(ticker).history(period="60d", interval="1h")
    except Exception as e:
        print("Error de datos", name, e)
        continue
    frames = {}
    for tf, d in (("15m", d15), ("1h", d1h)):
        if len(d):
            d = d[["Open", "High", "Low", "Close"]].dropna()
            d.index = d.index.tz_convert("UTC")
            frames[tf] = d
    if "1h" in frames:   # la vela de 4h se construye desde la de 1h (barras alineadas a 00:00 UTC)
        frames["4h"] = frames["1h"].resample("4h").agg({"Open": "first", "High": "max", "Low": "min", "Close": "last"}).dropna()

    for tf, d in frames.items():
        d = d[d.index + pd.Timedelta(minutes=TF_MIN[tf]) <= now]   # solo velas cerradas
        if len(d) < 3:
            continue
        c1, c2 = d.iloc[-2], d.iloc[-1]
        t2 = d.index[-1]
        age = (now - (t2 + pd.Timedelta(minutes=TF_MIN[tf]))).total_seconds() / 60
        if age > MAX_AGE[tf]:
            continue
        hi, lo = c1["High"], c1["Low"]
        swept_low, swept_high = c2["Low"] < lo, c2["High"] > hi
        inside = lo <= c2["Close"] <= hi
        if swept_low and not swept_high and inside:
            kind = "alcista"
        elif swept_high and not swept_low and inside:
            kind = "bajista"
        else:
            continue
        key = f"{name}|{tf}|{t2.isoformat()}"
        if key in sent:
            continue
        # gráfico
        sub = d.iloc[-SHOW:]
        fig, ax = plt.subplots(figsize=(10, 5.5))
        for i, (t, r) in enumerate(sub.iterrows()):
            col = "#2e7d32" if r["Close"] >= r["Open"] else "#c62828"
            ax.plot([i, i], [r["Low"], r["High"]], color="black", lw=1, zorder=3)
            ax.add_patch(Rectangle((i - 0.3, min(r["Open"], r["Close"])), 0.6, max(abs(r["Close"] - r["Open"]), 1e-9), fc=col, ec="black", lw=0.8, zorder=4))
        x1 = len(sub) - 2
        for y, lab, ls in ((hi, "CRH", "--"), (lo, "CRL", "--"), ((hi + lo) / 2, "50%", ":")):
            ax.plot([x1 - 0.5, len(sub) + 1.5], [y, y], color="black", ls=ls, lw=1.1, zorder=2)
            ax.text(len(sub) + 1.7, y, f"{lab}  {y:,.5g}", va="center", fontsize=9)
        ax.annotate("C1 (rango)", (x1, lo), xytext=(x1 - 4, lo - (hi - lo) * 0.25), fontsize=9, arrowprops=dict(arrowstyle="->"))
        ax.annotate("C2 (barrido)", (x1 + 1, c2["Low"] if kind == "alcista" else c2["High"]), xytext=(x1 - 1, (lo - (hi - lo) * 0.45) if kind == "alcista" else (hi + (hi - lo) * 0.45)), fontsize=9, arrowprops=dict(arrowstyle="->"))
        ax.set_title(f"{name} · {tf.upper()} · CRT {kind}", fontsize=13, fontweight="bold", loc="left")
        ax.set_xticks(range(0, len(sub), 4)); ax.set_xticklabels([t.strftime("%d/%m %H:%M") for t in sub.index[::4]], rotation=30, fontsize=8)
        ax.set_xlim(-1, len(sub) + 9); ax.grid(alpha=0.2)
        for s in ("top", "right"): ax.spines[s].set_visible(False)
        fig.tight_layout()
        path = f"{OUT}/{name}_{tf}.png"
        fig.savefig(path, dpi=130, facecolor="white"); plt.close(fig)
        signals.append((name, tf, kind, hi, lo, t2, path, key))

if signals:
    srv = smtplib.SMTP_SSL("smtp.gmail.com", 465)
    srv.login(user, pwd)
    for name, tf, kind, hi, lo, t2, path, key in signals:
        msg = EmailMessage()
        msg["Subject"] = f"CRT {kind} | {name} | {tf.upper()}"
        msg["From"], msg["To"] = user, to
        txt = (f"Mercado: {name}\nTemporalidad: {tf.upper()}\nTipo: CRT {kind}\n"
               f"CRH: {hi:,.5g}\nCRL: {lo:,.5g}\n50%: {(hi + lo) / 2:,.5g}\n"
               f"Vela C2 cerrada: {t2.strftime('%Y-%m-%d %H:%M')} UTC\n\n"
               "Confirma el TBS en el timeframe bajo antes de entrar. Alerta informativa, no es asesoría financiera.")
        msg.set_content(txt)
        msg.add_alternative("<html><body><pre style='font-family:sans-serif'>" + txt + "</pre><img src='cid:chart' style='max-width:100%'></body></html>", subtype="html")
        msg.get_payload()[1].add_related(open(path, "rb").read(), "image", "png", cid="<chart>")
        srv.send_message(msg)
        sent.append(key)
        print("Enviado:", key)
    srv.quit()
else:
    print("Sin señales nuevas")

json.dump(sent[-500:], open("sent.json", "w"))
