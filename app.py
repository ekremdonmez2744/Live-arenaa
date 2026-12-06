
import os
import json
import time
import threading
import unicodedata
from pathlib import Path

from flask import Flask, jsonify, request, render_template_string
from TikTokLive import TikTokLiveClient
from TikTokLive.events import CommentEvent, ConnectEvent

# =========================
# AYARLAR
# =========================

APP_DIR = Path(__file__).resolve().parent
DATA_FILE = APP_DIR / "scores.json"
QUESTIONS_FILE = APP_DIR / "questions.json"

TIKTOK_USERNAME = os.getenv("TIKTOK_USERNAME", "ekrmdnmz").lstrip("@")
ADMIN_PIN = os.getenv("ADMIN_PIN", "change-me")

QUESTION_SECONDS = max(5, int(os.getenv("QUESTION_SECONDS", "30")))
POINTS_PER_CORRECT = max(1, int(os.getenv("POINTS_PER_CORRECT", "10")))

app = Flask(__name__)
lock = threading.RLock()

client = None
timer_thread = None

state = {
    "running": False,
    "connected": False,
    "message": "LIVE ARENA hazır",
    "question_index": 0,
    "question_started": None,
    "question_ends": None,
    "round_id": 0,
}

seen_by_question = {}


# =========================
# SORULAR
# =========================

def load_questions():
    if not QUESTIONS_FILE.exists():
        raise FileNotFoundError("questions.json dosyası bulunamadı.")

    with open(QUESTIONS_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    if not isinstance(data, list) or not data:
        raise ValueError("En az bir soru bulunmalıdır.")

    for q in data:
        if not all(k in q for k in ("question", "A", "B", "correct")):
            raise ValueError("Soru formatı hatalı.")

        if q["correct"] not in ("A", "B"):
            raise ValueError("Doğru cevap A veya B olmalıdır.")

    return data


QUESTIONS = load_questions()


# =========================
# PUANLAR
# =========================

def load_scores():
    if not DATA_FILE.exists():
        return {}

    try:
        data = json.loads(DATA_FILE.read_text(encoding="utf-8"))

        if not isinstance(data, dict):
            return {}

        return {
            str(name): max(0, int(points))
            for name, points in data.items()
        }

    except Exception:
        return {}


scores = load_scores()


def save_scores():
    temp_file = DATA_FILE.with_suffix(".tmp")

    temp_file.write_text(
        json.dumps(scores, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )

    temp_file.replace(DATA_FILE)


# =========================
# YARDIMCI FONKSİYONLAR
# =========================

def clean_answer(value):
    value = unicodedata.normalize(
        "NFKC", str(value or "")
    ).strip().upper()

    if value in ("A", "B"):
        return value

    return None


def current_question():
    return QUESTIONS[state["question_index"] % len(QUESTIONS)]


def leaderboard():
    result = [
        {"username": name, "points": points}
        for name, points in scores.items()
    ]

    result.sort(
        key=lambda x: (
            -x["points"],
            x["username"].casefold()
        )
    )

    return result[:20]


def public_state():
    q = current_question()

    remaining = 0

    if state["running"] and state["question_ends"]:
        remaining = max(
            0,
            int(state["question_ends"] - time.time())
        )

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
        "leaderboard": leaderboard(),
        "round_id": state["round_id"],
        "points_per_correct": POINTS_PER_CORRECT
    }


# =========================
# TIKTOK YORUMLARI
# =========================

def award_comment(event):

    with lock:

        if not state["running"] or not state["connected"]:
            return

        if not getattr(event, "user", None):
            return

        username = (
            getattr(event.user, "unique_id", None)
            or getattr(event.user, "nickname", None)
        )

        answer = clean_answer(
            getattr(event, "comment", "")
        )

        if not username or not answer:
            return

        question_key = (
            state["round_id"],
            state["question_index"]
        )

        answered = seen_by_question.setdefault(
            question_key, set()
        )

        # Her yarışmacı her soru turunda bir cevap verebilir.
        if username in answered:
            return

        answered.add(username)

        q = current_question()

        if answer == q["correct"]:

            scores[username] = (
                scores.get(username, 0)
                + POINTS_PER_CORRECT
            )

            save_scores()


# =========================
# SORU SAYACI
# =========================

def question_clock():

    while True:

        time.sleep(0.5)

        with lock:

            if not state["running"]:
                return

            if (
                state["question_ends"]
                and time.time() >= state["question_ends"]
            ):

                state["question_index"] = (
                    state["question_index"] + 1
                ) % len(QUESTIONS)

                state["round_id"] += 1

                now = time.time()

                state["question_started"] = now
                state["question_ends"] = (
                    now + QUESTION_SECONDS
                )


# =========================
# TIKTOK BAĞLANTISI
# =========================

def connect_tiktok():

    global client

    try:

        new_client = TikTokLiveClient(
            unique_id=TIKTOK_USERNAME
        )

        client = new_client

        @new_client.on(ConnectEvent)
        async def on_connect(event):

            with lock:

                state["connected"] = True
                state["message"] = (
                    f"@{TIKTOK_USERNAME} canlı yayınına bağlandı."
                )

        async def on_comment(event):
            award_comment(event)

        new_client.add_listener(
            CommentEvent,
            on_comment
        )

        new_client.run()

        with lock:

            state["connected"] = False

            if state["running"]:
                state["message"] = (
                    "TikTok bağlantısı sona erdi."
                )

    except Exception as exc:

        with lock:

            state["connected"] = False

            state["message"] = (
                "TikTok bağlantı hatası: "
                + str(exc)[:180]
            )


# =========================
# ANA SAYFA
# =========================

@app.route("/")
def index():
    return render_template_string(HTML)


@app.route("/manifest.json")
def manifest():

    from flask import send_from_directory

    return send_from_directory(
        APP_DIR,
        "manifest.json",
        mimetype="application/manifest+json"
    )


@app.route("/service-worker.js")
def service_worker():

    from flask import send_from_directory

    response = send_from_directory(
        APP_DIR,
        "service-worker.js",
        mimetype="application/javascript"
    )

    response.headers["Cache-Control"] = "no-cache"

    return response


# =========================
# API
# =========================

@app.route("/api/state")
def api_state():

    with lock:
        return jsonify(public_state())


@app.route("/api/health")
def health():

    return jsonify({
        "ok": True,
        "application": "LIVE ARENA"
    })


def check_pin(data):

    return (
        ADMIN_PIN != "change-me"
        and data.get("pin") == ADMIN_PIN
    )


# =========================
# BAŞLAT
# =========================

@app.route("/api/start", methods=["POST"])
def start():

    global timer_thread

    data = request.get_json(silent=True) or {}

    if not check_pin(data):

        return jsonify({
            "ok": False,
            "error": "Yönetici PIN'i hatalı veya ayarlanmamış."
        }), 403

    with lock:

        if state["running"]:

            return jsonify({
                "ok": True,
                "message": "Sistem zaten çalışıyor."
            })

        state["running"] = True
        state["connected"] = False
        state["message"] = "TikTok canlı yayınına bağlanılıyor..."

        state["question_index"] = 0
        state["round_id"] += 1

        now = time.time()

        state["question_started"] = now
        state["question_ends"] = now + QUESTION_SECONDS

    timer_thread = threading.Thread(
        target=question_clock,
        daemon=True
    )

    timer_thread.start()

    threading.Thread(
        target=connect_tiktok,
        daemon=True
    ).start()

    return jsonify({
        "ok": True,
        "message": "LIVE ARENA başlatıldı."
    })


# =========================
# DURDUR
# =========================

@app.route("/api/stop", methods=["POST"])
def stop():

    data = request.get_json(silent=True) or {}

    if not check_pin(data):

        return jsonify({
            "ok": False,
            "error": "Yönetici PIN'i hatalı."
        }), 403

    with lock:

        state["running"] = False
        state["connected"] = False
        state["question_ends"] = None

        state["message"] = "LIVE ARENA durduruldu."

    return jsonify({
        "ok": True,
        "message": "Sistem durduruldu."
    })


# =========================
# PUAN SIFIRLAMA
# =========================

@app.route("/api/reset", methods=["POST"])
def reset():

    data = request.get_json(silent=True) or {}

    if not check_pin(data):

        return jsonify({
            "ok": False,
            "error": "Yönetici PIN'i hatalı."
        }), 403

    with lock:

        scores.clear()
        seen_by_question.clear()

        save_scores()

    return jsonify({
        "ok": True,
        "message": "Bütün puanlar sıfırlandı."
    })


# =========================
# TASARIM VE EKRAN
# =========================

HTML = r"""
<!DOCTYPE html>
<html lang="tr">

<head>

<meta charset="UTF-8">

<meta name="viewport"
content="width=device-width, initial-scale=1">

<meta name="theme-color" content="#090b18">

<meta name="apple-mobile-web-app-capable"
content="yes">

<link rel="manifest" href="/manifest.json">

<title>LIVE ARENA</title>

<style>

* {
    box-sizing: border-box;
}

body {
    margin: 0;
    background: #090b18;
    color: white;
    font-family: Arial, sans-serif;
}

main {
    max-width: 850px;
    margin: auto;
    padding: 18px;
}

.brand {
    text-align: center;
    font-size: 34px;
    font-weight: 900;
    letter-spacing: 4px;
    color: #ffcf5a;
    padding: 15px;
    text-shadow: 0 0 20px #ffcf5a55;
}

.status {
    text-align: center;
    color: #aeb6d4;
    padding: 10px;
    margin-bottom: 15px;
}

.panel {
    background: #171b31;
    border: 1px solid #343b60;
    border-radius: 18px;
    padding: 20px;
    margin: 15px 0;
    box-shadow: 0 5px 20px #0005;
}

h2 {
    font-size: 21px;
    margin: 0 0 16px;
}

.timer {
    font-size: 48px;
    font-weight: 900;
    color: #ffcf5a;
    text-align: center;
    margin: 15px;
}

.choice {
    background: #252b49;
    border-radius: 12px;
    padding: 16px;
    margin: 10px 0;
    font-size: 18px;
}

.rank {
    display: flex;
    justify-content: space-between;
    padding: 13px 8px;
    border-bottom: 1px solid #303653;
}

.rank:first-child {
    color: #ffcf5a;
    font-weight: bold;
}

button {
    border: none;
    border-radius: 10px;
    padding: 14px;
    font-size: 14px;
    font-weight: bold;
    margin: 5px 2px;
    background: #ffcf5a;
    color: #171717;
    cursor: pointer;
}

button.stop {
    background: #e34c65;
    color: white;
}

button.reset {
    background: #657099;
    color: white;
}

input {
    width: 100%;
    padding: 14px;
    border-radius: 10px;
    border: 1px solid #657099;
    background: #0e1224;
    color: white;
    margin: 10px 0;
    font-size: 16px;
}

.small {
    font-size: 13px;
    color: #aeb6d4;
    line-height: 1.6;
}

.status-dot {
    display: inline-block;
    width: 9px;
    height: 9px;
    background: #ffcf5a;
    border-radius: 50%;
    margin-right: 7px;
}

.footer {
    text-align: center;
    color: #657099;
    font-size: 12px;
    padding: 20px;
}

</style>

</head>

<body>

<main>

<div class="brand">
LIVE ARENA
</div>

<div id="status" class="status">
Sistem yükleniyor...
</div>

<div class="panel">

<div class="timer" id="timer">
30
</div>

<h2 id="question">
Soru bekleniyor
</h2>

<div class="choice">
<b>A:</b>
<span id="a"></span>
</div>

<div class="choice">
<b>B:</b>
<span id="b"></span>
</div>

<div class="small">
TikTok canlı yayın yorumlarına yalnızca A veya B yazın.
<br>
Her soruda bir cevap hakkınız vardır.
<br>
Doğru cevap:
<span id="points">10</span> puan.
</div>

</div>

<div class="panel">

<h2>🏆 İLK 20 YARIŞMACI</h2>

<div id="ranking">
Henüz puan yok.
</div>

</div>

<div class="panel">

<h2>YÖNETİCİ PANELİ</h2>

<input
id="pin"
type="password"
placeholder="Yönetici PIN kodu"
autocomplete="current-password"
>

<button onclick="action('start')">
SİSTEMİ BAŞLAT
</button>

<button class="stop"
onclick="action('stop')">
DURDUR
</button>

<button class="reset"
onclick="resetScores()">
PUANLARI SIFIRLA
</button>

<div class="small">
Yönetici işlemleri PIN korumalıdır.
</div>

</div>

<div class="footer">
LIVE ARENA • AUTOMATIC LIVE QUIZ SYSTEM
</div>

</main>

<script>

async function refresh() {

    try {

        const response = await fetch('/api/state');

        if (!response.ok) {
            throw new Error("Sunucu yanıt vermedi.");
        }

        const s = await response.json();

        document.getElementById('status').textContent =
            s.message +
            (s.connected ? ' • TikTok BAĞLANDI' : '');

        document.getElementById('timer').textContent =
            s.remaining;

        document.getElementById('question').textContent =
            s.question;

        document.getElementById('a').textContent =
            s.A;

        document.getElementById('b').textContent =
            s.B;

        document.getElementById('points').textContent =
            s.points_per_correct;

        const ranking = document.getElementById('ranking');

        const rows = s.leaderboard || [];

        if (!rows.length) {

            ranking.textContent = 'Henüz puan yok.';

        } else {

            ranking.replaceChildren();

            rows.forEach((player, index) => {

                const row = document.createElement('div');
                row.className = 'rank';

                const name = document.createElement('span');
                name.textContent =
                    (index + 1) + '. ' + player.username;

                const points = document.createElement('b');
                points.textContent =
                    player.points + ' puan';

                row.appendChild(name);
                row.appendChild(points);

                ranking.appendChild(row);

            });

        }

    } catch (error) {

        document.getElementById('status').textContent =
            'Sunucuya bağlanılamadı.';

    }

}


async function action(name) {

    const pin = document.getElementById('pin').value;

    if (!pin) {
        alert('Önce yönetici PIN kodunu girin.');
        return;
    }

    try {

        const response = await fetch('/api/' + name, {

            method: 'POST',

            headers: {
                'Content-Type': 'application/json'
            },

            body: JSON.stringify({pin: pin})

        });

        const data = await response.json();

        alert(data.message || data.error);

        refresh();

    } catch (error) {

        alert('İşlem gerçekleştirilemedi.');

    }

}


function resetScores() {

    if (!confirm(
        'Bütün yarışmacıların puanları sıfırlansın mı?'
    )) {
        return;
    }

    action('reset');

}


if ('serviceWorker' in navigator) {

    window.addEventListener('load', () => {

        navigator.serviceWorker.register(
            '/service-worker.js'
        ).catch(() => {});

    });

}

setInterval(refresh, 1000);

refresh();

</script>

</body>
</html>
"""


# =========================
# SUNUCU
# =========================

if __name__ == "__main__":

    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", "5000")),
        debug=False,
        threaded=True
    )
