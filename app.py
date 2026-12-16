import os
import logging
from flask import Flask, request, jsonify

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)

@app.get("/")
def home():
    return jsonify({
        "service": "adsgram-reward-api",
        "status": "running",
        "note": "Reward callbacks are not credited until provider verification is configured."
    })

@app.get("/health")
def health():
    return jsonify({"ok": True}), 200

@app.get("/reward")
def reward_callback():
    # AdsGram replaces [userId] in the configured Reward URL.
    user_id = request.args.get("userid") or request.args.get("userId")

    if not user_id:
        return jsonify({"ok": False, "error": "missing_user_id"}), 400

    # IMPORTANT:
    # Do not credit a wallet from an unverified GET request.
    # Configure the official AdsGram callback authentication/signature
    # according to the current publisher documentation before enabling
    # any balance updates. This endpoint intentionally records no reward.
    logging.warning("Received unverified reward callback for user_id=%s", user_id)

    return jsonify({
        "ok": True,
        "status": "received_pending_verification",
        "credited": False
    }), 202

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "10000"))
    app.run(host="0.0.0.0", port=port)
