"""Free, zero-server Telegram approval gate for automated Instagram Reels.

Flow (runs inside GitHub Actions using secrets TELEGRAM_BOT_TOKEN & TELEGRAM_CHAT_ID):
1. Sends the rendered output.mp4 (or direct link if >48 MB) + caption + Approve/Reject buttons.
2. Polls Telegram getUpdates until the owner (exact TELEGRAM_CHAT_ID) taps a button or timeout hits.
3. Writes decision ('approved' | 'rejected' | 'timeout' | 'skipped_no_config') to stdout/exit-status/GITHUB_OUTPUT.
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import requests

API_BASE = "https://api.telegram.org/bot{token}/{method}"
MAX_TELEGRAM_VIDEO_BYTES = 48 * 1024 * 1024  # Telegram Bot API limit is 50 MB


def _tg_call(token: str, method: str, data: dict | None = None, files: dict | None = None, timeout: int = 120) -> dict:
    url = API_BASE.format(token=token, method=method)
    r = requests.post(url, data=data, files=files, timeout=timeout)
    try:
        payload = r.json()
    except Exception:
        r.raise_for_status()
        raise RuntimeError(f"Telegram {method} returned non-JSON ({r.status_code})")
    if not payload.get("ok"):
        raise RuntimeError(f"Telegram {method} failed: {payload.get('description', r.text[:200])}")
    return payload.get("result")


def _drain_old_updates(token: str) -> int:
    """Return next update_id offset so old button taps never accidentally approve a new reel."""
    try:
        updates = _tg_call(token, "getUpdates", data={"timeout": 0, "allowed_updates": json.dumps(["callback_query"])}, timeout=20)
        if updates:
            return int(updates[-1]["update_id"]) + 1
    except Exception as exc:
        print(f"[telegram] Warning: could not drain old updates: {exc}")
    return 0


def _send_preview(
    token: str,
    chat_id: str,
    video_path: Path,
    video_url: str,
    caption: str,
    tag: str,
    timeout_minutes: int,
) -> int:
    short_caption = (
        f"🎬 New Reel Ready for Approval ({tag})\n\n"
        f"{caption[:650].strip()}\n\n"
        f"⏳ Tap within {timeout_minutes} min to post on Instagram (otherwise skipped safely)."
    )
    reply_markup = json.dumps(
        {
            "inline_keyboard": [
                [
                    {"text": "✅ Approve & Post", "callback_data": f"approve:{tag}"},
                    {"text": "❌ Reject / Skip", "callback_data": f"reject:{tag}"},
                ]
            ]
        }
    )

    if video_path.exists() and video_path.stat().st_size <= MAX_TELEGRAM_VIDEO_BYTES:
        with video_path.open("rb") as vf:
            msg = _tg_call(
                token,
                "sendVideo",
                data={
                    "chat_id": chat_id,
                    "caption": short_caption[:1024],
                    "supports_streaming": "true",
                    "reply_markup": reply_markup,
                },
                files={"video": (video_path.name, vf, "video/mp4")},
                timeout=180,
            )
    else:
        msg_text = f"{short_caption}\n\n🔗 Watch MP4: {video_url}"
        msg = _tg_call(
            token,
            "sendMessage",
            data={
                "chat_id": chat_id,
                "text": msg_text[:4000],
                "reply_markup": reply_markup,
            },
            timeout=60,
        )
    return int(msg["message_id"])


def _answer_and_update(
    token: str,
    chat_id: str,
    message_id: int,
    callback_id: str,
    toast_text: str,
    status_line: str,
    is_video: bool,
) -> None:
    try:
        _tg_call(token, "answerCallbackQuery", data={"callback_query_id": callback_id, "text": toast_text}, timeout=20)
    except Exception as exc:
        print(f"[telegram] answerCallbackQuery warning: {exc}")
    try:
        method = "editMessageCaption" if is_video else "editMessageText"
        field = "caption" if is_video else "text"
        _tg_call(
            token,
            method,
            data={
                "chat_id": chat_id,
                "message_id": str(message_id),
                field: status_line[:1024],
                "reply_markup": json.dumps({"inline_keyboard": []}),
            },
            timeout=20,
        )
    except Exception as exc:
        print(f"[telegram] edit message warning: {exc}")


def wait_for_approval(
    *,
    token: str,
    chat_id: str,
    video_path: Path,
    video_url: str,
    caption: str,
    tag: str,
    timeout_minutes: int = 30,
) -> str:
    """Send preview to Telegram owner and wait for Approve / Reject / Timeout."""
    is_video = video_path.exists() and video_path.stat().st_size <= MAX_TELEGRAM_VIDEO_BYTES
    offset = _drain_old_updates(token)
    msg_id = _send_preview(token, chat_id, video_path, video_url, caption, tag, timeout_minutes)
    print(f"[telegram] Sent preview message_id={msg_id}; waiting up to {timeout_minutes} min for owner approval...")

    deadline = time.time() + max(60, timeout_minutes * 60)
    target_approve = f"approve:{tag}"
    target_reject = f"reject:{tag}"

    while time.time() < deadline:
        remaining = int(deadline - time.time())
        poll_wait = max(1, min(25, remaining))
        try:
            updates = _tg_call(
                token,
                "getUpdates",
                data={
                    "offset": str(offset),
                    "timeout": str(poll_wait),
                    "allowed_updates": json.dumps(["callback_query"]),
                },
                timeout=poll_wait + 20,
            )
        except Exception as exc:
            print(f"[telegram] getUpdates retry after error: {exc}")
            time.sleep(5)
            continue

        for upd in updates or []:
            offset = max(offset, int(upd["update_id"]) + 1)
            cq = upd.get("callback_query")
            if not cq:
                continue
            from_chat = str(((cq.get("message") or {}).get("chat") or {}).get("id", ""))
            from_user = str((cq.get("from") or {}).get("id", ""))
            if from_chat != str(chat_id) and from_user != str(chat_id):
                print(f"[telegram] Ignored tap from unauthorized user={from_user} chat={from_chat}")
                continue
            cb_data = str(cq.get("data", ""))
            cb_id = str(cq.get("id", ""))
            if cb_data == target_approve:
                _answer_and_update(
                    token, chat_id, msg_id, cb_id,
                    "Approved! Posting to Instagram...",
                    f"✅ Approved ({tag})! Uploading to Instagram now...",
                    is_video,
                )
                return "approved"
            if cb_data == target_reject:
                _answer_and_update(
                    token, chat_id, msg_id, cb_id,
                    "Skipped! Not posted.",
                    f"❌ Rejected ({tag}) — NOT posted to Instagram.",
                    is_video,
                )
                return "rejected"

    try:
        _tg_call(
            token,
            "sendMessage",
            data={
                "chat_id": chat_id,
                "text": f"⏰ Approval timed out ({timeout_minutes} min) for {tag} — NOT posted to Instagram.\nWatch anytime: {video_url}",
            },
            timeout=20,
        )
    except Exception:
        pass
    return "timeout"


def notify_result(token: str, chat_id: str, text: str) -> None:
    if not (token and chat_id):
        return
    try:
        _tg_call(token, "sendMessage", data={"chat_id": chat_id, "text": text[:4000]}, timeout=20)
    except Exception as exc:
        print(f"[telegram] notify warning: {exc}")


def _write_output(decision: str) -> None:
    gh_out = os.environ.get("GITHUB_OUTPUT", "").strip()
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"decision={decision}\n")
    print(f"[telegram] DECISION={decision}")


def main() -> None:
    mode = sys.argv[1] if len(sys.argv) > 1 else "approve"
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

    if mode == "notify":
        msg = os.environ.get("TELEGRAM_NOTIFY_TEXT", "Reel posted to Instagram!")
        notify_result(token, chat_id, msg)
        return

    if not (token and chat_id):
        print("[telegram] TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID not configured — skipping approval gate.")
        _write_output("skipped_no_config")
        return

    video_path = Path(os.environ.get("VIDEO_PATH", "output.mp4"))
    video_url = os.environ.get("VIDEO_URL", "").strip()
    caption = Path(os.environ.get("CAPTION_PATH", "caption.txt")).read_text(encoding="utf-8") if Path(os.environ.get("CAPTION_PATH", "caption.txt")).exists() else ""
    tag = os.environ.get("RELEASE_TAG", "reel").strip()
    timeout_min = int(os.environ.get("APPROVAL_TIMEOUT_MINUTES", "45"))

    decision = wait_for_approval(
        token=token,
        chat_id=chat_id,
        video_path=video_path,
        video_url=video_url,
        caption=caption,
        tag=tag,
        timeout_minutes=timeout_min,
    )
    _write_output(decision)


if __name__ == "__main__":
    main()
