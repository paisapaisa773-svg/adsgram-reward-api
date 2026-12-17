import os
import logging
import re
import html
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from flask import Flask, request, jsonify

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)

REWARD_PER_VERIFIED_AD_INR = int(os.environ.get("REWARD_PER_VERIFIED_AD_INR", "10"))
ADSGRAM_BLOCK_ID = os.environ.get("ADSGRAM_BLOCK_ID", "65886")

@app.get("/")
def home():
    return jsonify({
        "service": "adsgram-reward-api",
        "status": "running",
        "adsgram_ad_fetch_enabled": bool(os.environ.get("ADSGRAM_TOKEN")),
        "reward_crediting_enabled": False,
        "note": "Ad fetch is separate from wallet rewards. No balance is credited by this service."
    })

@app.get("/health")
def health():
    return jsonify({"ok": True}), 200


@app.get("/miniapp")
def miniapp():
    # Mini App ads require a separate AdsGram app Reward block ID.
    # Do not reuse the Telegram Bot block ID automatically.
    block_id = os.environ.get("ADSGRAM_MINIAPP_BLOCK_ID", "").strip()
    page = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<script src="https://sad.adsgram.ai/js/sad.min.js"></script>
<title>Ads Earning</title>
<style>
:root{color-scheme:light;font-family:Arial,sans-serif}
*{box-sizing:border-box}body{margin:0;background:#f3f7ff;color:#17233b;padding:22px}
.wrap{max-width:480px;margin:28px auto;background:#fff;border-radius:22px;padding:22px;box-shadow:0 8px 28px #163d7518}
.logo{font-size:13px;color:#55709b;font-weight:700;letter-spacing:1px}
h1{font-size:25px;margin:12px 0 8px}.desc{color:#60708a;line-height:1.5;font-size:14px}
.art{height:150px;border-radius:16px;margin:18px 0;background:linear-gradient(135deg,#dbeafe,#eef2ff);display:flex;align-items:center;justify-content:center;font-size:54px}
button{width:100%;border:0;border-radius:13px;padding:16px;background:#159447;color:white;font-size:17px;font-weight:700}
button:disabled{opacity:.5}.status{font-size:13px;color:#53647e;line-height:1.5;margin-top:15px;text-align:center}
.small{font-size:11px;color:#8a96a9;text-align:center;margin-top:18px}
</style>
</head>
<body>
<main class="wrap">
<div class="logo">ADS EARNING</div>
<h1>Sponsored Advertisement</h1>
<p class="desc">Tap below to watch an available rewarded advertisement.</p>
<div class="art">📺</div>
<button id="watch" disabled>▶ WATCH AD</button>
<div id="status" class="status">Checking ad service…</div>
<div class="small">Ad completion is not the same as wallet credit. Rewards remain pending until server-side verification is configured.</div>
</main>
<script>
const BLOCK_ID = __BLOCK_ID_JSON__;
const tg = window.Telegram && window.Telegram.WebApp;
if (tg) { tg.ready(); tg.expand(); }
const button = document.getElementById("watch");
const statusEl = document.getElementById("status");
if (!BLOCK_ID) {
  statusEl.textContent = "Mini App ad block is not configured yet. Add ADSGRAM_MINIAPP_BLOCK_ID in Render after creating a Reward block for Mini Apps in AdsGram.";
} else if (!window.Adsgram) {
  statusEl.textContent = "Ads service could not load. Please try again later.";
} else {
  button.disabled = false;
  statusEl.textContent = "Ready. Press WATCH AD to start.";
}
button.addEventListener("click", async () => {
  if (!BLOCK_ID || !window.Adsgram) return;
  button.disabled = true;
  statusEl.textContent = "Loading advertisement…";
  try {
    const controller = window.Adsgram.init({blockId: BLOCK_ID});
    const result = await controller.show();
    if (result && result.done && !result.error) {
      statusEl.textContent = "Advertisement finished. Return to the bot; reward is pending server-side verification.";
    } else {
      statusEl.textContent = "Advertisement was not completed. No reward was issued.";
    }
  } catch (e) {
    statusEl.textContent = "No completed ad was confirmed. Please try again later.";
  } finally {
    button.disabled = false;
  }
});
</script>
</body>
</html>"""
    page = page.replace("__BLOCK_ID_JSON__", json.dumps(block_id))
    return page, 200, {"Content-Type": "text/html; charset=utf-8"}

@app.get("/ad")
def get_ad():
    user_id = request.args.get("tgid", "").strip()
    token = os.environ.get("ADSGRAM_TOKEN", "").strip()

    if not user_id or not user_id.isdigit():
        return jsonify({"ok": False, "error": "valid_tgid_required"}), 400
    if not token:
        return jsonify({"ok": False, "error": "adsgram_token_not_configured"}), 503

    params = urlencode({
        "tgid": user_id,
        "blockid": ADSGRAM_BLOCK_ID,
        "language": "hi",
        "token": token
    })
    url = "https://api.adsgram.ai/advbot?" + params
    req = Request(url, headers={"User-Agent": "AdsEarningBot/1.0"})

    try:
        with urlopen(req, timeout=15) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        logging.warning("AdsGram returned HTTP %s", exc.code)
        return jsonify({"ok": False, "error": "adsgram_upstream_error", "upstream_status": exc.code}), 502
    except (URLError, TimeoutError, ValueError):
        logging.exception("AdsGram ad request failed")
        return jsonify({"ok": False, "error": "adsgram_unavailable_or_invalid_response"}), 502

    if not isinstance(payload, dict) or not payload.get("click_url"):
        return jsonify({"ok": True, "ad_available": False, "message": "No ad available right now."}), 200

    # Return ad copy as plain text and the primary click destination only.
    # Do not expose the provider's reward URL as an unverified wallet-credit mechanism.
    raw_text = payload.get("text_html", "")
    ad_text = html.unescape(re.sub(r"<[^>]*>", " ", str(raw_text)))
    ad_text = re.sub(r"\\s+", " ", ad_text).strip()

    return jsonify({
        "ok": True,
        "ad_available": True,
        "ad_text": ad_text[:4000],
        "click_url": payload.get("click_url"),
        "button_name": payload.get("button_name") or "Open ad",
        "image_url": payload.get("image_url")
    }), 200

@app.get("/reward")
def reward_callback():
    user_id = request.args.get("userid") or request.args.get("userId")
    if not user_id:
        return jsonify({"ok": False, "error": "missing_user_id"}), 400

    logging.warning("Received unverified reward callback for user_id=%s", user_id)
    return jsonify({
        "ok": True,
        "status": "received_pending_verification",
        "requested_reward_inr": REWARD_PER_VERIFIED_AD_INR,
        "credited": False
    }), 202

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)
