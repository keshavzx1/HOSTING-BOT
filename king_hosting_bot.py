#!/usr/bin/env python3
"""
KING HOSTING BOT — starter Telegram management bot

Setup:
1. Put your BotFather token in BOT_TOKEN below.
2. Put your numeric Telegram user ID in ADMIN_ID below.
3. Run: python king_hosting_bot.py

This starter bot accepts and stores .py files and provides a basic menu.
It DOES NOT execute uploaded code. Running untrusted uploads safely requires
a separate, isolated server/container with strict resource and network limits.
"""

import json
import os
import time
import urllib.request
import urllib.parse
from pathlib import Path

BOT_TOKEN = "9021824740:AAGCwDYAFdHor8QsJIkGwbaAnyQBM-R7d9Q"
ADMIN_ID = 9230279938  # Replace with your numeric Telegram user ID

API = f"https://api.telegram.org/bot{BOT_TOKEN}"
FILES_DIR = Path("uploaded_bots")
DATA_FILE = Path("hosting_data.json")
FILES_DIR.mkdir(exist_ok=True)


def load_data():
    if DATA_FILE.exists():
        try:
            return json.loads(DATA_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"files": {}}


data = load_data()


def save_data():
    DATA_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")


def api(method, payload=None):
    payload = payload or {}
    body = urllib.parse.urlencode(payload).encode()
    req = urllib.request.Request(f"{API}/{method}", data=body)
    with urllib.request.urlopen(req, timeout=40) as response:
        return json.loads(response.read().decode())


def send_message(chat_id, text, keyboard=None):
    payload = {"chat_id": chat_id, "text": text}
    if keyboard:
        payload["reply_markup"] = json.dumps(keyboard)
    api("sendMessage", payload)


def main_keyboard():
    return {
        "keyboard": [
            [{"text": "📤 Upload Python File"}, {"text": "📁 My Files"}],
            [{"text": "⭐ Hosting Plans"}, {"text": "👨‍💻 Contact Admin"}],
        ],
        "resize_keyboard": True
    }


def inline_keyboard(buttons):
    return {
        "inline_keyboard": [
            [{"text": label, "callback_data": value}]
            for label, value in buttons
        ]
    }


def get_file_path(file_id, filename):
    result = api("getFile", {"file_id": file_id})
    remote_path = result["result"]["file_path"]
    url = f"https://api.telegram.org/file/bot{BOT_TOKEN}/{remote_path}"
    safe_name = Path(filename).name.replace("..", "_")
    destination = FILES_DIR / safe_name
    with urllib.request.urlopen(url, timeout=60) as response:
        destination.write_bytes(response.read())
    return str(destination)


def handle_message(message):
    chat_id = message["chat"]["id"]
    user = message.get("from", {})
    user_id = user.get("id")
    text = message.get("text", "")

    if text == "/start":
        send_message(
            chat_id,
            "☁️ KING HOSTING BOT\n\n"
            "Welcome! Yahan se apni Python bot file submit kar sakte ho.\n"
            "Note: File receive/store hoti hai; is starter version mein "
            "uploaded code execute nahi hota.",
            main_keyboard()
        )
        return

    if text == "/admin":
        if user_id != ADMIN_ID:
            send_message(chat_id, "⛔ Admin access only.")
            return
        total_users = len(data["files"])
        send_message(
            chat_id,
            f"👑 ADMIN PANEL\nUsers with submitted files: {total_users}\n"
            f"Stored files: {sum(len(v) for v in data['files'].values())}"
        )
        return

    if text == "📤 Upload Python File":
        send_message(chat_id, "Apni .py file document ke roop mein bhejo.")
        return

    if text == "📁 My Files":
        files = data["files"].get(str(user_id), [])
        if not files:
            send_message(chat_id, "Abhi tumhari koi file submit nahi hui.")
        else:
            listing = "\n".join(f"• {item['name']}" for item in files)
            send_message(chat_id, "📁 Tumhari submitted files:\n" + listing)
        return

    if text == "⭐ Hosting Plans":
        send_message(
            chat_id,
            "⭐ FREE PLAN\n• File submission\n• Basic file list\n\n"
            "💎 PREMIUM PLAN\n• Premium features admin approval ke baad\n\n"
            "Is demo mein paid payment ya live hosting activate nahi hai."
        )
        return

    if text == "👨‍💻 Contact Admin":
        send_message(chat_id, "Admin se contact karne ke liye apne bot owner ko message karo.")
        return

    document = message.get("document")
    if document:
        filename = document.get("file_name", "uploaded_file")
        if not filename.lower().endswith(".py"):
            send_message(chat_id, "❌ Sirf .py file submit kar sakte ho.")
            return
        if document.get("file_size", 0) > 5 * 1024 * 1024:
            send_message(chat_id, "❌ File 5 MB se chhoti honi chahiye.")
            return
        try:
            saved_path = get_file_path(document["file_id"], filename)
            entry = {
                "name": Path(filename).name,
                "path": saved_path,
                "submitted_at": int(time.time())
            }
            data["files"].setdefault(str(user_id), []).append(entry)
            save_data()
            send_message(
                chat_id,
                "✅ File successfully receive ho gayi!\n"
                "⚠️ Security ke liye is starter bot mein file run nahi hoti."
            )
        except Exception as exc:
            send_message(chat_id, f"File receive nahi ho saki: {exc}")
        return

    send_message(chat_id, "Menu use karo ya /start bhejo.", main_keyboard())


def main():
    if BOT_TOKEN == "PASTE_BOTFATHER_TOKEN_HERE":
        raise SystemExit("Pehle code mein BOT_TOKEN set karo.")
    offset = 0
    print("KING HOSTING BOT started.")
    while True:
        try:
            updates = api("getUpdates", {"timeout": 30, "offset": offset})
            for update in updates.get("result", []):
                offset = update["update_id"] + 1
                if "message" in update:
                    handle_message(update["message"])
        except KeyboardInterrupt:
            print("Bot stopped.")
            break
        except Exception as exc:
            print("Polling error:", exc)
            time.sleep(5)


if __name__ == "__main__":
    main()
