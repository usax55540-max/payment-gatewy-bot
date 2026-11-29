import base64
import io
import os
import re
import secrets
import threading
import time
from collections import defaultdict, deque
from urllib.parse import quote

import qrcode
import requests
from flask import Flask, Response, jsonify, request

# ---- Render > Environment me ye set karo ----
API_KEY = os.environ["gwx_Dzk8BWr92K8GfneWiK0E0iovWvVEi80d"]                      # gwx_... (code me mat likhna)
UPI_ID = os.environ.get("UPI_ID", "vanshx9@ybl")
PAYEE = os.environ.get("PAYEE_NAME", "VanshX")
GATEWAY = os.environ.get("GATEWAY_URL", "https://fk-01.onrender.com").rstrip("/")
PRICE = 1
TTL = 1800

HDR = {"X-API-Key": API_KEY, "Content-Type": "application/json"}
app = Flask(__name__)

PAGE = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Gateway X · Secure Pay</title>
<style>
*{box-sizing:border-box;margin:0}
body{min-height:100vh;display:grid;place-items:center;padding:20px;color:#eef0ff;font-family:Inter,system-ui,Segoe UI,Arial,sans-serif;
background:radial-gradient(900px 500px at 15% 10%,#3b1d8f55,transparent),radial-gradient(800px 500px at 90% 90%,#0e7c9a44,transparent),#080915}
.card{width:100%;max-width:400px;padding:30px 26px;border-radius:26px;text-align:center;position:relative;
background:linear-gradient(160deg,#ffffff14,#ffffff06);border:1px solid #ffffff22;backdrop-filter:blur(18px);box-shadow:0 30px 80px #000a}
.brand{font-weight:800;letter-spacing:.18em;font-size:12px;color:#a99bff;margin-bottom:6px}
h1{font-size:25px;margin-bottom:6px}
p.sub{color:#9aa0c8;font-size:14px;line-height:1.5}
.price{font-size:54px;font-weight:800;margin:18px 0 4px;background:linear-gradient(90deg,#fff,#b9a8ff);-webkit-background-clip:text;background-clip:text;color:transparent}
.btn{display:block;width:100%;padding:15px;border:0;border-radius:14px;font-size:16px;font-weight:700;color:#fff;cursor:pointer;text-decoration:none;
background:linear-gradient(90deg,#6d4aff,#00b8d9);box-shadow:0 10px 30px #6d4aff55;transition:transform .15s}
.btn:hover{transform:translateY(-2px)}.btn.ghost{background:#ffffff14;box-shadow:none;margin-top:10px;font-size:14px}
.view{display:none;animation:in .4s ease}.view.on{display:block}
@keyframes in{from{opacity:0;transform:translateY(10px)}to{opacity:1}}
.qrbox{display:inline-block;padding:12px;background:#fff;border-radius:20px;margin:16px 0 10px;box-shadow:0 0 0 6px #ffffff10,0 0 50px #6d4aff66}
.qrbox img{width:210px;height:210px;display:block}
.amt{font-size:30px;font-weight:800}
.meta{font-size:12.5px;color:#9aa0c8;margin-top:4px;word-break:break-all}
.meta b{color:#dcd6ff;font-weight:600}
.status{display:flex;align-items:center;justify-content:center;gap:10px;margin:18px 0 6px;padding:11px;border-radius:12px;background:#ffffff0d;font-size:13.5px;color:#cfd3ff}
.dot{width:10px;height:10px;border-radius:50%;background:#3ddc97;animation:pulse 1.4s infinite}
@keyframes pulse{0%{box-shadow:0 0 0 0 #3ddc9788}100%{box-shadow:0 0 0 12px #3ddc9700}}
.timer{font-size:12px;color:#8a90b8;margin-bottom:12px}
.spin{width:46px;height:46px;border:4px solid #ffffff22;border-top-color:#8b6dff;border-radius:50%;margin:30px auto 14px;animation:rot .8s linear infinite}
@keyframes rot{to{transform:rotate(360deg)}}
.tick{width:120px;height:120px;margin:6px auto 10px;filter:drop-shadow(0 0 25px #3ddc97aa)}
.tick circle{fill:none;stroke:#3ddc97;stroke-width:5;stroke-dasharray:314;stroke-dashoffset:314;animation:draw .7s ease forwards;transform-origin:center;transform:rotate(-90deg)}
.tick path{fill:none;stroke:#3ddc97;stroke-width:6;stroke-linecap:round;stroke-linejoin:round;stroke-dasharray:60;stroke-dashoffset:60;animation:draw .5s .65s ease forwards}
@keyframes draw{to{stroke-dashoffset:0}}
.ok h2{font-size:27px;background:linear-gradient(90deg,#3ddc97,#9bffd4);-webkit-background-clip:text;background-clip:text;color:transparent;animation:pop .6s .9s both}
.ok .rows{animation:pop .6s 1.1s both}
@keyframes pop{from{opacity:0;transform:scale(.85)}to{opacity:1;transform:scale(1)}}
.rows{margin:16px 0;padding:14px;border-radius:14px;background:#ffffff0d;font-size:13.5px;text-align:left}
.rows div{display:flex;justify-content:space-between;gap:12px;padding:5px 0}.rows span{color:#9aa0c8}.rows b{word-break:break-all;text-align:right}
#toast{position:fixed;left:50%;bottom:28px;transform:translateX(-50%);background:#ff4d6d;padding:11px 18px;border-radius:12px;font-size:14px;display:none;z-index:9}
canvas{position:fixed;inset:0;pointer-events:none;z-index:5}
.foot{margin-top:18px;font-size:11.5px;color:#6c7199}
</style>
</head>
<body>
<canvas id="cf"></canvas>
<div class="card">
  <div class="brand">GATEWAY X</div>

  <div class="view on" id="v-home">
    <h1>Secure Payment</h1>
    <p class="sub">Instant UPI payment with automatic verification.</p>
    <div class="price">₹1</div>
    <p class="sub" style="margin-bottom:22px">One-time payment · No extra charges</p>
    <button class="btn" onclick="pay()">⚡ Pay ₹1 Now</button>
  </div>

  <div class="view" id="v-load"><div class="spin"></div><p class="sub">Creating your secure order…<br>(first time 30-60 sec lag sakte hain)</p></div>

  <div class="view" id="v-pay">
    <h1>Scan &amp; Pay</h1>
    <div class="qrbox"><img id="qr" alt="UPI QR"></div>
    <div class="amt" id="amt"></div>
    <div class="meta">UPI: <b id="upi"></b></div>
    <div class="meta">Order: <b id="oid"></b></div>
    <div class="status"><span class="dot"></span>Payment will be verified automatically</div>
    <div class="timer">Expires in <span id="t">30:00</span></div>
    <a class="btn" id="open" href="#">Open UPI App</a>
    <p class="sub" style="font-size:12px;margin-top:12px">⚠ Bilkul yahi amount pay karo, warna verify nahi hoga.</p>
  </div>

  <div class="view ok" id="v-ok">
    <svg class="tick" viewBox="0 0 120 120"><circle cx="60" cy="60" r="50"/><path d="M38 62l16 16 30-34"/></svg>
    <h2>Payment Received!</h2>
    <p class="sub">Thank you, your payment is confirmed.</p>
    <div class="rows">
      <div><span>Amount</span><b id="ok-amt"></b></div>
      <div><span>Order ID</span><b id="ok-oid"></b></div>
      <div><span>UTR</span><b id="ok-utr"></b></div>
    </div>
    <button class="btn ghost" onclick="reset()">Make another payment</button>
  </div>

  <div class="view" id="v-exp">
    <h1>⌛ Order Expired</h1>
    <p class="sub" style="margin:10px 0 20px">Payment nahi mila. Naya order banao.</p>
    <button class="btn" onclick="reset()">Try again</button>
  </div>

  <div class="foot">🔒 Secured by Gateway X</div>
</div>
<div id="toast"></div>

<script>
const $=s=>document.querySelector(s);
let oid=null,pollId=null,tickId=null,deadline=0,busy=false;

function view(n){document.querySelectorAll('.view').forEach(v=>v.classList.remove('on'));$('#v-'+n).classList.add('on')}
function toast(m){const t=$('#toast');t.textContent=m;t.style.display='block';setTimeout(()=>t.style.display='none',3500)}
function stop(){clearInterval(pollId);clearInterval(tickId)}
function reset(){stop();oid=null;view('home')}

async function pay(){
  view('load');
  try{
    const r=await fetch('/api/create',{method:'POST'});
    const d=await r.json();
    if(!r.ok) throw new Error(d.error||'Order nahi bana');
    oid=d.order_id;
    $('#qr').src=d.qr; $('#amt').textContent='₹'+d.amount.toFixed(2);
    $('#upi').textContent=d.upi_id; $('#oid').textContent=d.order_id; $('#open').href=d.link;
    deadline=Date.now()+d.ttl*1000;
    view('pay');
    tickId=setInterval(timer,1000); timer();
    pollId=setInterval(check,2000);
  }catch(e){toast(e.message);view('home')}
}

function timer(){
  const s=Math.max(0,Math.floor((deadline-Date.now())/1000));
  $('#t').textContent=String(Math.floor(s/60)).padStart(2,'0')+':'+String(s%60).padStart(2,'0');
  if(!s){stop();view('exp')}
}

async function check(){
  if(busy||!oid) return; busy=true;
  try{
    const d=await (await fetch('/api/status/'+oid)).json();
    if(d.status==='paid'){stop();success(d)}
    else if(d.status==='expired'){stop();view('exp')}
  }catch(e){} finally{busy=false}
}

function success(d){
  $('#ok-amt').textContent='₹'+Number(d.amount||0).toFixed(2);
  $('#ok-oid').textContent=oid; $('#ok-utr').textContent=d.utr||'—';
  view('ok'); confetti();
  if(navigator.vibrate) navigator.vibrate([120,60,120]);
}

/* confetti */
function confetti(){
  const c=$('#cf'),x=c.getContext('2d');c.width=innerWidth;c.height=innerHeight;
  const cols=['#6d4aff','#00b8d9','#3ddc97','#ffd166','#ff6b9d'];
  const P=Array.from({length:150},()=>({x:innerWidth/2,y:innerHeight/2.4,vx:(Math.random()-.5)*16,vy:Math.random()*-14-3,
    s:Math.random()*8+4,r:Math.random()*6,vr:(Math.random()-.5)*.4,c:cols[Math.random()*5|0]}));
  let f=0;(function loop(){
    x.clearRect(0,0,c.width,c.height);
    P.forEach(p=>{p.vy+=.3;p.x+=p.vx;p.y+=p.vy;p.r+=p.vr;x.save();x.translate(p.x,p.y);x.rotate(p.r);x.fillStyle=p.c;x.fillRect(-p.s/2,-p.s/2,p.s,p.s*.6);x.restore()});
    if(++f<200) requestAnimationFrame(loop); else x.clearRect(0,0,c.width,c.height);
  })();
}
</script>
</body>
</html>
"""

_hits, _lock = defaultdict(deque), threading.Lock()


def too_many(ip):
    now = time.time()
    with _lock:
        q = _hits[ip]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= 4:
            return True
        q.append(now)
        return False


def qr_data_url(text):
    buf = io.BytesIO()
    qrcode.make(text, box_size=8, border=2).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


@app.get("/")
def home():
    return Response(PAGE, mimetype="text/html")


@app.get("/health")
def health():
    return jsonify(status="ok")


@app.post("/api/create")
def create():
    ip = request.headers.get("X-Forwarded-For", request.remote_addr or "").split(",")[0].strip()
    if too_many(ip):
        return jsonify(error="Bahut zyada requests. 1 minute baad try karo."), 429
    oid = f"web{int(time.time())}{secrets.token_hex(3)}"
    try:
        r = requests.post(f"{GATEWAY}/api/order", json={"order_id": oid, "amount": PRICE},
                          headers=HDR, timeout=60)
        d = r.json()
    except Exception:
        return jsonify(error="Gateway server se connect nahi hua. Dobara try karo."), 502
    if not r.ok or "pay_amount" not in d:
        return jsonify(error=d.get("error", "Order nahi bana")), 502
    amt = float(d["pay_amount"])
    link = f"upi://pay?pa={UPI_ID}&pn={quote(PAYEE)}&am={amt:.2f}&cu=INR&tn={quote('Order ' + oid)}"
    return jsonify(order_id=oid, amount=amt, upi_id=UPI_ID, link=link,
                   qr=qr_data_url(link), ttl=TTL)


@app.get("/api/status/<oid>")
def status(oid):
    if not re.fullmatch(r"[A-Za-z0-9_]{1,64}", oid):
        return jsonify(status="invalid"), 400
    try:
        r = requests.get(f"{GATEWAY}/api/verify/{oid}", headers=HDR, timeout=15)
        if r.status_code == 404:
            return jsonify(status="unknown")
        d = r.json()
    except Exception:
        return jsonify(status="error")
    return jsonify(status=d.get("status", "error"), utr=d.get("utr"), amount=d.get("pay_amount"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 10000)))
