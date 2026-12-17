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
