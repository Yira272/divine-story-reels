"""Automatic Instagram Reels analytics & growth-insight engine (Official Graph API v27.0).

Supports both official Meta token types:
- Instagram Login token (starts with 'IG', uses graph.instagram.com/v27.0)
- Facebook Login / Page token (uses graph.facebook.com/v27.0 + IG_USER_ID)

Reads secrets:
- IG_ACCESS_TOKEN (required to activate)
- IG_USER_ID (required for Facebook Login token; auto-resolved for Instagram Login)

Outputs:
- ig_insights.json (read by main.py so Gemini optimizes every new Reel from REAL data!)
- Optional Telegram Manager Report when TELEGRAM_BOT_TOKEN & TELEGRAM_CHAT_ID are set.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

API_VERSION = "v27.0"
IST = timezone(timedelta(hours=5, minutes=30))
INSIGHTS_FILE = Path("ig_insights.json")
METRICS_TO_TRY = (
    "views",
    "reach",
    "likes",
    "comments",
    "shares",
    "saved",
    "total_interactions",
    "ig_reels_avg_watch_time",
    "reels_skip_rate",
)


def _api_base(token: str) -> str:
    return "https://graph.instagram.com" if token.startswith("IG") else "https://graph.facebook.com"


def _get(url: str, params: dict, timeout: int = 30) -> dict:
    r = requests.get(url, params=params, timeout=timeout)
    data = r.json() if r.content else {}
    if not r.ok or "error" in data:
        err = data.get("error", {})
        msg = err.get("message", r.text[:200]) if isinstance(err, dict) else str(err)
        raise RuntimeError(f"IG Graph API error ({r.status_code}): {msg}")
    return data


def _resolve_user_id(base: str, token: str, configured_id: str) -> str:
    if configured_id:
        return configured_id
    if base == "https://graph.instagram.com":
        me = _get(f"{base}/{API_VERSION}/me", {"fields": "id,username", "access_token": token})
        return str(me["id"])
    raise RuntimeError("IG_USER_ID is required when using a Facebook Login (non-IG) token.")


def _fetch_media_insights(base: str, media_id: str, token: str) -> dict[str, float]:
    out: dict[str, float] = {}
    # Request full set first; if one metric unsupported on account type, query individually gracefully.
    try:
        resp = _get(
            f"{base}/{API_VERSION}/{media_id}/insights",
            {"metric": ",".join(METRICS_TO_TRY), "access_token": token},
        )
        for item in resp.get("data", []):
            name = item.get("name")
            vals = item.get("values") or []
            if name and vals and isinstance(vals[0].get("value"), (int, float)):
                out[name] = float(vals[0]["value"])
        return out
    except Exception:
        pass

    for metric in METRICS_TO_TRY:
        try:
            resp = _get(
                f"{base}/{API_VERSION}/{media_id}/insights",
                {"metric": metric, "access_token": token},
            )
            items = resp.get("data", [])
            if items and items[0].get("values"):
                val = items[0]["values"][0].get("value")
                if isinstance(val, (int, float)):
                    out[metric] = float(val)
        except Exception:
            continue
    return out


def _parse_ist_hour(ts: str) -> int | None:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
        return dt.astimezone(IST).hour
    except Exception:
        return None


def _score_reel(rec: dict) -> float:
    views = float(rec.get("views", 0))
    shares = float(rec.get("shares", 0))
    saved = float(rec.get("saved", 0))
    comments = float(rec.get("comments", 0))
    likes = float(rec.get("likes", 0))
    skip_rate = float(rec.get("reels_skip_rate", 50.0)) if "reels_skip_rate" in rec else 50.0
    # Weight shares & saves heavily because Instagram Reels algorithm prioritizes sends/saves + low skip rate
    retention_bonus = max(0.0, 100.0 - skip_rate) * 2.0
    return views + shares * 12.0 + saved * 10.0 + comments * 6.0 + likes * 1.5 + retention_bonus


def build_recommendations(reels: list[dict], summary: dict) -> list[str]:
    tips: list[str] = []
    avg_skip = summary.get("avg_skip_rate")
    avg_watch = summary.get("avg_watch_time_s")
    avg_views = summary.get("avg_views", 0)
    total_shares = sum(int(r.get("shares", 0)) for r in reels)
    total_saves = sum(int(r.get("saved", 0)) for r in reels)

    if avg_skip is not None and avg_skip >= 45:
        tips.append(f"3s skip rate is {avg_skip:.1f}% (high) -> make opening hook <= 6 words with immediate shock/contrast!")
    elif avg_skip is not None:
        tips.append(f"3s skip rate is {avg_skip:.1f}% (solid) -> keep punchy number/contrast hooks!")

    if avg_watch is not None and avg_watch < 14:
        tips.append(f"Avg watch time is {avg_watch:.1f}s -> tighten pacing, add cliffhanger midpoint, and use loop ending!")
    elif avg_watch is not None and avg_watch >= 22:
        tips.append(f"Strong avg watch time ({avg_watch:.1f}s) -> keep 55-75s complete storytelling arc!")

    if avg_views > 0 and total_shares < max(1, len(reels) * 2):
        tips.append("Low shares/sends -> end every caption & finale with a DM-share trigger ('Apne dost ko bhejo jo...')!")
    if avg_views > 0 and total_saves < max(1, len(reels) * 2):
        tips.append("Low saves -> include memorable Vedic facts, lessons, or Part 1/2 checklists worth saving!")
    best_hr = summary.get("best_hour_ist")
    if best_hr is not None:
        tips.append(f"Best performing posting hour so far: ~{best_hr:02d}:00 IST.")
    if not tips:
        tips.append("Keep testing diverse hooks (<=7 words), DM-share CTAs, and consistent daily character-rich visuals.")
    return tips


def analyze_account(token: str, configured_user_id: str = "", limit: int = 20) -> dict:
    base = _api_base(token)
    user_id = _resolve_user_id(base, token, configured_user_id)

    profile = _get(
        f"{base}/{API_VERSION}/{user_id}",
        {"fields": "id,username,followers_count,media_count", "access_token": token},
    )
    media_resp = _get(
        f"{base}/{API_VERSION}/{user_id}/media",
        {
            "fields": "id,caption,media_type,media_product_type,timestamp,permalink,like_count,comments_count",
            "limit": str(limit),
            "access_token": token,
        },
    )

    reels: list[dict] = []
    for item in media_resp.get("data", []):
        if item.get("media_product_type") not in ("REELS", "VIDEO", None) and item.get("media_type") != "VIDEO":
            continue
        ins = _fetch_media_insights(base, str(item["id"]), token)
        rec = {
            "id": str(item["id"]),
            "caption_snippet": str(item.get("caption") or "").replace("\n", " ")[:95],
            "timestamp": str(item.get("timestamp") or ""),
            "hour_ist": _parse_ist_hour(str(item.get("timestamp") or "")),
            "permalink": str(item.get("permalink") or ""),
            "likes": int(ins.get("likes", item.get("like_count", 0) or 0)),
            "comments": int(ins.get("comments", item.get("comments_count", 0) or 0)),
            "views": int(ins.get("views", 0)),
            "reach": int(ins.get("reach", 0)),
            "shares": int(ins.get("shares", 0)),
            "saved": int(ins.get("saved", 0)),
        }
        if "ig_reels_avg_watch_time" in ins:
            # Meta returns milliseconds on Reels avg watch time
            raw_wt = ins["ig_reels_avg_watch_time"]
            rec["avg_watch_time_s"] = round(raw_wt / 1000.0, 1) if raw_wt > 300 else round(raw_wt, 1)
        if "reels_skip_rate" in ins:
            rec["reels_skip_rate"] = round(ins["reels_skip_rate"], 1)
        rec["score"] = round(_score_reel(rec), 1)
        reels.append(rec)

    ranked = sorted(reels, key=lambda r: r["score"], reverse=True)
    avg_views = round(sum(r["views"] for r in reels) / len(reels), 1) if reels else 0.0
    skips = [r["reels_skip_rate"] for r in reels if "reels_skip_rate" in r]
    watches = [r["avg_watch_time_s"] for r in reels if "avg_watch_time_s" in r]

    hour_scores: dict[int, list[float]] = {}
    for r in reels:
        if r.get("hour_ist") is not None:
            hour_scores.setdefault(int(r["hour_ist"]), []).append(r["score"])
    best_hour = (
        max(hour_scores.items(), key=lambda kv: sum(kv[1]) / len(kv[1]))[0]
        if hour_scores
        else None
    )

    summary = {
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "username": str(profile.get("username", "eternal.stories.hq")),
        "followers_count": int(profile.get("followers_count", 0) or 0),
        "media_count": int(profile.get("media_count", 0) or 0),
        "analyzed_reels": len(reels),
        "avg_views": avg_views,
        "avg_skip_rate": round(sum(skips) / len(skips), 1) if skips else None,
        "avg_watch_time_s": round(sum(watches) / len(watches), 1) if watches else None,
        "best_hour_ist": best_hour,
        "top_reels": [
            {
                "caption": r["caption_snippet"],
                "views": r["views"],
                "shares": r["shares"],
                "saved": r["saved"],
                "likes": r["likes"],
                "avg_watch_time_s": r.get("avg_watch_time_s"),
                "reels_skip_rate": r.get("reels_skip_rate"),
            }
            for r in ranked[:3]
        ],
        "weak_reels": [
            {
                "caption": r["caption_snippet"],
                "views": r["views"],
                "shares": r["shares"],
                "reels_skip_rate": r.get("reels_skip_rate"),
            }
            for r in ranked[-3:]
        ] if len(ranked) >= 4 else [],
    }
    summary["recommendations"] = build_recommendations(reels, summary)
    return summary


def format_telegram_report(summary: dict) -> str:
    lines = [
        f"📊 Instagram Manager Report — @{summary.get('username', 'eternal.stories.hq')}",
        f"👥 Followers: {summary.get('followers_count', 0)} | Reels analyzed: {summary.get('analyzed_reels', 0)}",
        f"👁 Avg Views: {summary.get('avg_views', 0)}",
    ]
    if summary.get("avg_watch_time_s") is not None:
        lines.append(f"⏱ Avg Watch Time: {summary['avg_watch_time_s']}s")
    if summary.get("avg_skip_rate") is not None:
        lines.append(f"⏭ Avg 3s Skip Rate: {summary['avg_skip_rate']}%")
    if summary.get("best_hour_ist") is not None:
        lines.append(f"🕒 Best Hour: ~{summary['best_hour_ist']:02d}:00 IST")

    tops = summary.get("top_reels") or []
    if tops:
        lines.append("\n🔥 Top Winning Reels:")
        for idx, r in enumerate(tops, 1):
            lines.append(f"{idx}. {r['views']} views | {r['shares']} shares | {r['saved']} saves — {r['caption'][:48]}")

    tips = summary.get("recommendations") or []
    if tips:
        lines.append("\n🎯 Next Reel Strategy:")
        for t in tips[:4]:
            lines.append(f"• {t}")
    return "\n".join(lines)


def main() -> None:
    token = os.environ.get("IG_ACCESS_TOKEN", "").strip()
    user_id = os.environ.get("IG_USER_ID", "").strip()
    if not token:
        print("[ig_analytics] IG_ACCESS_TOKEN not set — skipping live Instagram analytics pull.")
        return

    summary = analyze_account(token, configured_user_id=user_id, limit=20)
    INSIGHTS_FILE.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[ig_analytics] Saved {INSIGHTS_FILE} ({summary['analyzed_reels']} reels, avg_views={summary['avg_views']})")

    tg_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if tg_token and tg_chat:
        from src.telegram_approval import notify_result
        notify_result(tg_token, tg_chat, format_telegram_report(summary))
        print("[ig_analytics] Sent daily report to Telegram.")


if __name__ == "__main__":
    main()
