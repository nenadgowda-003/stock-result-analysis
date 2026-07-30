"""
Pluggable call notifier. Always writes data/calls/<date>.json; optionally a
macOS notification and Telegram (when TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID set).
No channel is a hard dependency.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import subprocess

import requests

import config


def _fmt(call: dict) -> str:
    if call["direction"] == "NO-TRADE":
        return f"{call['symbol']}: NO-TRADE (score {call['score']})"
    return (f"{call['symbol']} {call['direction']} [{call['call_type']}] "
            f"score {call['score']} ({call['conviction']}) | "
            f"entry {call['entry_low']}-{call['entry_high']} "
            f"stop {call['stop']} target {call['target']} "
            f"x{call['lots']} lots of {call['lot_size']}")


def _write_sheet(call: dict) -> None:
    os.makedirs(config.CALLS_DIR, exist_ok=True)
    path = os.path.join(config.CALLS_DIR, f"{dt.date.today().isoformat()}.json")
    sheet = []
    if os.path.exists(path):
        with open(path) as fh:
            sheet = json.load(fh)
    sheet.append(call)
    with open(path, "w") as fh:
        json.dump(sheet, fh, indent=1, default=str)


def _macos(text: str) -> None:
    try:
        subprocess.run(
            ["osascript", "-e",
             f'display notification "{text}" with title "F&O Result Call"'],
            timeout=5, capture_output=True)
    except Exception:
        pass


def _telegram(text: str) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return
    try:
        requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                      json={"chat_id": chat, "text": text}, timeout=10)
    except Exception:
        pass


def notify(call: dict) -> None:
    text = _fmt(call)
    _write_sheet(call)
    _macos(text)
    _telegram(text)
    print(f"[call] {text}")
