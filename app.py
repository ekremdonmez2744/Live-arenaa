import os
import json
import time
import threading
import unicodedata
from pathlib import Path

from flask import Flask, jsonify, request, render_template_string
from TikTokLive import TikTokLiveClient
from TikTokLive.events import CommentEvent, ConnectEvent

APP_DIR = Path(__file__).parent
DATA_FILE = APP_DIR / "scores.json"
QUESTIONS_FILE = APP_DIR / "questions.json"

TIKTOK_USERNAME = os.getenv("TIKTOK_USERNAME", "ekrmdnmz").lstrip("@")
ADMIN_PIN = os.getenv("ADMIN_PIN", "change-me")
QUESTION_SECONDS = int(os.getenv("QUESTION_SECONDS", "30"))
POINTS_PER_CORRECT = int(os.getenv("POINTS_PER_CORRECT", "10"))

app = Flask(__name__, static_folder=".", static_url_path="")
lock = threading.RLock()
state = {
    "running": False,
    "connected": False,
    "message": "Sistem beklemede",
    "question_index": 0,
    "question_started": None,
    "question_ends": None,
    "round_id": 0,
}
client = None
timer_thread = None
seen_by_question = {}

def load_questions():
    with open(QUESTIONS_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not data:
        raise ValueError("questions.json içinde en az bir soru olmalı.")
    for q in data:
        if not {"question", "A", "B", "correct"} <= set(q):
            raise ValueError("Her soruda question, A, B ve correct alanları olmalı.")
        if q["correct"] not in ("A", "B"):
            raise ValueError("correct alanı yalnızca A veya B olabilir.")
    return data

QUESTIONS = load_questions()

def load_scores():
    if DATA_FILE.exists():
        try:
            return json.loads(DATA_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {}

scores = load_scores()

def save_scores():
    DATA_FILE.write_text(json.dumps(scores, ensure_ascii=False, indent=2), encoding="utf-8")

def clean_answer(text):
    value = unicodedata.normalize("NFKC", (text or "").strip()).upper()
    return value if value in ("A", "B") else None

def current_question():
    return QUESTIONS[state["question_index"] % len(QUESTIONS)]

def public_state():
    q = current_question()
    remaining = 0
    if state["question_ends"]:
        remaining = max(0, int(state["question_ends"] - time.time()))
    ranking = sorted(
        [{"username": name, "points": points} for name, points in scores.items()],
        key=lambda x: (-x["points"], x["username"].casefold())
    )[:20]
    return {
        "running": state["running"],
        "connected": state["connected"],
        "message": state["message"],
        "question_number": state["question_index"] + 1,
        "question_total": len(QUESTIONS),
        "question": q["question"],
        "A": q["A"],
        "B": q["B"],
        "remaining": remaining,
        "leaderboard": ranking,
    }

def award_comment(event):
    if not state["running"] or not state["connected"]:
        return
    if not getattr(event, "user", None):
        return
    username = getattr(event.user, "unique_id", None) or getattr(event.user, "nickname", None)
    answer = clean_answer(getattr(event, "comment", ""))
    if not username or not answer:
        return
    with lock:
        q = current_question()
        question_key = state["question_index"]
        already = seen_by_question.setdefault(question_key, set())
        if username in already:
            return
        already.add(username)
        if answer == q["correct"]:
            scores[username] = scores.get(username, 0) + POINTS_PER_CORRECT
            save_scores()

def question_clock():
    while True:
        time.sleep(0.5)
        with lock:
            if not state["running"]:
                return
            if state["question_ends"] and time.time() >= state["question_ends"]:
                state["question_index"] = (state["question_index"] + 1) % len(QUESTIONS)
                state["round_id"] += 1
                state["question_started"] = time.time()
                state["question_ends"] = time.time() + QUESTION_SECONDS

def connect_tiktok():
    global client
    try:
        client = TikTokLiveClient(unique_id=TIKTOK_USERNAME)

        @client.on(ConnectEvent)
        async def on_connect(event):
            with lock:
                state["connected"] = True
                state["message"] = f"@{TIKTOK_USERNAME} canlı yayınına bağlandı"

        async def on_comment(event):
            award_comment(event)

        client.add_listener(CommentEvent, on_comment)
        client.run()
    except Exception as exc:
        with lock:
            state["connected"] = False
            state["message"] = "LIVE ARENA hazır"
            @app.route("/<path:filename>")
def uploaded_file(filename):
    from flask import send_from_directory
    return send_from_directory(APP_DIR, filename)
@app.route("/manifest.json")
def pwa_manifest():
    return app.response_class(
        open("manifest.json", encoding="utf-8").read(),
        mimetype="application/manifest+json"
    )

@app.route("/service-worker.js")
def service_worker():
    return app.response_class(
        open("service-worker.js", encoding="utf-8").read(),
        mimetype="application/javascript"
    )
@app.route("/")
def index():
    return render_template_string(HTML)

@app.route("/api/state")
def api_state():
    with lock:
        return jsonify(public_state())

@app.route("/api/start", methods=["POST"])
def start():
    global timer_thread
    data = request.get_json(silent=True) or {}
    if data.get("pin") != ADMIN_PIN:
        return jsonify({"ok": False, "error": "Yönetici PIN'i yanlış."}), 403
    with lock:
        if state["running"]:
            return jsonify({"ok": True, "message": "Sistem zaten çalışıyor."})
        state["running"] = True
        state["connected"] = False
        state["message"] = "TikTok canlı yayınına bağlanılıyor..."
        state["question_index"] = 0
        state["question_started"] = time.time()
        state["question_ends"] = time.time() + QUESTION_SECONDS
    timer_thread = threading.Thread(target=question_clock, daemon=True)
    timer_thread.start()
    threading.Thread(target=connect_tiktok, daemon=True).start()
    return jsonify({"ok": True, "message": "Sistem başlatıldı."})

@app.route("/api/stop", methods=["POST"])
def stop():
    data = request.get_json(silent=True) or {}
    if data.get("pin") != ADMIN_PIN:
        return jsonify({"ok": False, "error": "Yönetici PIN'i yanlış."}), 403
    with lock:
        state["running"] = False
        state["message"] = "Sistem durduruldu. TikTok bağlantısı sonlandırma işlemi bağlantı kitaplığına bağlıdır."
    return jsonify({"ok": True, "message": state["message"]})

@app.route("/api/reset", methods=["POST"])
def reset():
    data = request.get_json(silent=True) or {}
    if data.get("pin") != ADMIN_PIN:
        return jsonify({"ok": False, "error": "Yönetici PIN'i yanlış."}), 403
    with lock:
        scores.clear()
        seen_by_question.clear()
        save_scores()
    return jsonify({"ok": True, "message": "Puan tablosu sıfırlandı."})

HTML = r"""
<!doctype html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="theme-color" content="#090b18">
<meta name="mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-title" content="LIVE ARENA">
<link rel="manifest" href="/manifest.json">
<title>LIVE ARENA</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#090b18;color:#fff;font-family:Arial,sans-serif}
main{max-width:900px;margin:auto;padding:18px}.brand{text-align:center;font-size:30px;font-weight:900;letter-spacing:3px;color:#ffcf5a}
.status{text-align:center;color:#aeb6d4;margin:10px 0 22px}.panel{background:#171b31;border:1px solid #343b60;border-radius:18px;padding:18px;margin:14px 0}
h2{font-size:23px;margin:0 0 16px}.choice{padding:14px;background:#252b49;border-radius:12px;margin:9px 0;font-size:18px}
.timer{font-size:34px;text-align:center;font-weight:bold;color:#ffcf5a}.rank{display:flex;justify-content:space-between;padding:10px;border-bottom:1px solid #303653}
button{border:0;border-radius:10px;padding:13px 18px;font-weight:bold;margin:5px;background:#ffcf5a;color:#171717}
input{padding:13px;border-radius:9px;border:1px solid #657099;background:#0e1224;color:white;width:100%;margin:8px 0}
.small{font-size:13px;color:#aeb6d4}.top{color:#ffcf5a;font-weight:bold}
</style></head><body><main>
<div class="brand">LIVE ARENA</div><div id="status" class="status">Sistem durumu yükleniyor...</div>
<div class="panel"><div id="timer" class="timer">30</div><h2 id="question">Soru bekleniyor</h2>
<div class="choice"><b>A:</b> <span id="a"></span></div><div class="choice"><b>B:</b> <span id="b"></span></div>
<div class="small">Cevap vermek için TikTok canlı yayın yorumlarına yalnızca A veya B yazın.</div></div>
<div class="panel"><h2>İLK 20 YARIŞMACI</h2><div id="ranking">Henüz puan yok.</div></div>
<div class="panel"><h2>Yönetici</h2><input id="pin" type="password" placeholder="Yönetici PIN'i">
<button onclick="action('start')">Sistemi başlat</button><button onclick="action('stop')">Durdur</button>
<button onclick="action('reset')">Puanları sıfırla</button><div class="small">Varsayılan PIN: change-me. Yayına almadan önce sunucuda ADMIN_PIN değerini değiştirin.</div>
</div></main>
<script>
async function refresh(){try{let s=await(await fetch('/api/state')).json();
document.getElementById('status').textContent=s.message+(s.connected?' • Bağlandı':'');
document.getElementById('timer').textContent=s.remaining;
document.getElementById('question').textContent=s.question;
document.getElementById('a').textContent=s.A;document.getElementById('b').textContent=s.B;
let r=s.leaderboard||[];document.getElementById('ranking').innerHTML=r.length?r.map((x,i)=>`<div class="rank"><span>${i+1}. ${escapeHtml(x.username)}</span><b>${x.points} puan</b></div>`).join(''):'Henüz puan yok.';
}catch(e){document.getElementById('status').textContent='Sunucuya bağlanılamadı.'}}
function escapeHtml(s){return String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
async function action(name){let pin=document.getElementById('pin').value;let res=await fetch('/api/'+name,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({pin})});let data=await res.json();alert(data.message||data.error);refresh();}
if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/service-worker.js");
  });
}setInterval(refresh,1000);refresh();
</script></body></html>
"""

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.getenv("PORT", "5000")), debug=False)
    
