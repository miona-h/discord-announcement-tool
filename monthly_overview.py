#!/usr/bin/env python3
"""月全体のイベント案内文を生成するモジュール"""

import re
from datetime import datetime
from typing import Dict, List, Any

try:
    import config
    GENRE_EMOJI_MAP = getattr(config, "GENRE_EMOJI_MAP", {})
except ImportError:
    GENRE_EMOJI_MAP = {}

# 育児と子育ては同一ジャンルとして「育児」に統一（グループ化・表記用）
GENRE_NORMALIZE = {"子育て": "育児"}

WEEKDAY_JA = ["月", "火", "水", "木", "金", "土", "日"]


def _infer_year(month: int) -> int:
    """年が分からない日付は、今日に一番近くなる年にする（12月に翌年1月分を作る場合は翌年）。"""
    today = datetime.now()
    month_index = today.year * 12 + today.month
    candidates = (today.year - 1, today.year, today.year + 1)
    return min(candidates, key=lambda y: abs(y * 12 + int(month) - month_index))


def _event_year(ev: Dict[str, Any]) -> int:
    """予定の開催年。Googleカレンダー由来なら _year、なければ月から推定。"""
    try:
        if ev.get("_year"):
            return int(ev["_year"])
    except (TypeError, ValueError):
        pass
    try:
        return _infer_year(int(str(ev.get("date", "")).strip().split("/")[0]))
    except (ValueError, IndexError):
        return datetime.now().year


def _parse_date_for_sort(date_str: str, time_str: str, year: int) -> datetime:
    """date "2/24", time "21:00" を datetime に変換（ソート用）"""
    if not date_str or not time_str:
        return datetime.max
    try:
        parts = str(date_str).strip().split("/")
        if len(parts) < 2:
            return datetime.max
        m, d = int(parts[0]), int(parts[1])
        t = str(time_str).strip()
        hour, minute = 0, 0
        if ":" in t:
            hp = t.split(":")
            hour = int(hp[0]) if hp else 0
            minute = int(hp[1]) if len(hp) > 1 else 0
        return datetime(year, m, d, hour, minute)
    except (ValueError, IndexError):
        return datetime.max


def _format_date_long(date_str: str, time_str: str, year: int) -> str:
    """2月24日（火）　21:00〜 形式"""
    try:
        parts = str(date_str).strip().split("/")
        if len(parts) < 2:
            return f"{date_str} {time_str}〜"
        m, d = int(parts[0]), int(parts[1])
        dt = datetime(year, m, d)
        w = WEEKDAY_JA[dt.weekday()]
        return f"{m}月{d}日（{w}）　{time_str}〜"
    except (ValueError, IndexError):
        return f"{date_str} {time_str}〜"


def _format_date_short(date_str: str, time_str: str, year: int) -> str:
    """2/24（火）21:00～ 形式"""
    try:
        parts = str(date_str).strip().split("/")
        if len(parts) < 2:
            return f"{date_str} {time_str}～"
        m, d = int(parts[0]), int(parts[1])
        dt = datetime(year, m, d)
        w = WEEKDAY_JA[dt.weekday()]
        return f"{m}/{d}（{w}）{time_str}～"
    except (ValueError, IndexError):
        return f"{date_str} {time_str}～"


# 絵文字除去用: 絵文字ブロック + ZWJ・♀♂・異体字選択子（🏃‍♀️等の続き字を残さない）
_EMOJI_STRIP_RE = re.compile(
    r"^[\s\U0001F300-\U0001F9FF\u200D\u2640\u2642\uFE0F]+"
)


def _genre_base(genre: str) -> str:
    """絵文字・ジャンル接尾を除いたベース名。育児・子育ては「育児」に統一"""
    if not genre:
        return ""
    g = _EMOJI_STRIP_RE.sub("", str(genre)).replace("ジャンル", "").strip()
    return GENRE_NORMALIZE.get(g, g) or g


def _genre_emoji(genre: str) -> str:
    """GENRE_EMOJI_MAP の絵文字を返す（例: スポット → 📍）"""
    if not genre:
        return ""
    base = _genre_base(genre)
    for keyword, emoji in GENRE_EMOJI_MAP.items():
        norm = GENRE_NORMALIZE.get(keyword, keyword)
        if keyword in genre or base == norm or base == keyword or norm in genre:
            return emoji or ""
    return ""


def _genre_display_name(genre: str) -> str:
    """表示用ジャンル名。育児・子育ては「育児ジャンル」に統一"""
    if not genre:
        return ""
    base = _genre_base(genre)
    return f"{base}ジャンル" if base else ""


def _num(i: int) -> str:
    """①②③形式の番号（1〜10は丸数字、それ以上は数字）"""
    return "①②③④⑤⑥⑦⑧⑨⑩"[i - 1] if 1 <= i <= 10 else str(i)


def build_monthly_overview(events: List[Dict[str, Any]], month_str: str) -> str:
    """
    イベント一覧から月全体の案内文を生成する。
    順序: フォロワー別グルコン（あれば）→ その他ジャンル（あれば）→ オン会（あれば）
          → 特別講義（あれば）→ 講師対談 → 生徒対談
          → ジャンル特化グルコン（ジャンルごと・日付順）
    """
    # 内部用キーを除いたコピーで、1イベント1件（当日告知のみ）
    clean = []
    for ed in events:
        ev = {k: v for k, v in ed.items() if not k.startswith("_") or k == "_year"}
        et = ev.get("event_type", "")
        event_identity = f"{et} {ev.get('event_name', '')}"
        if "成果報告" in event_identity:
            continue
        if "（当日告知）" not in et and "（事前告知）" not in et:
            continue
        clean.append(ev)

    special = []       # 特別講義
    instructor = []    # 講師対談
    student = []      # 生徒対談
    genre_events = []  # ジャンル特化グルコン
    follower_events = []  # フォロワー別グルコン
    online_events = []  # SnsClubオン会・万垢生限定オン会
    beginner_events = []  # 初心者ツール相談会
    other = []         # 既知のテンプレートに当てはまらないイベント

    for ev in clean:
        et = ev.get("event_type", "")
        event_name = str(ev.get("event_name", ""))
        # スプレッドシートに専用テンプレートがなくても、
        # カレンダーの予定名で判定して必ず独立表示する。
        event_identity = f"{et} {event_name}"
        if "フォロワー別" in event_identity and "グルコン" in event_identity:
            follower_events.append(ev)
        elif "初心者" in event_identity and "相談会" in event_identity:
            beginner_events.append(ev)
        elif "特別講義" in et:
            special.append(ev)
        elif "講師対談" in et:
            instructor.append(ev)
        elif "生徒対談" in et:
            student.append(ev)
        elif "ジャンル特化グルコン" in et:
            genre_events.append(ev)
        elif "オン会" in et:
            online_events.append(ev)
        else:
            other.append(ev)

    def sort_by_date(lst):
        return sorted(lst, key=lambda e: _parse_date_for_sort(e.get("date", ""), e.get("time", ""), _event_year(e)))

    instructor = sort_by_date(instructor)
    student = sort_by_date(student)
    genre_events = sort_by_date(genre_events)
    follower_events = sort_by_date(follower_events)
    online_events = sort_by_date(online_events)
    beginner_events = sort_by_date(beginner_events)
    other = sort_by_date(other)

    lines = [f"# {month_str}のイベント案内📢", ""]

    # フォロワー別グルコンは、専用テンプレートの有無にかかわらず最上部に表示。
    if follower_events:
        lines.append("## 【フォロワー別グルコン】")
        lines.append("")
        for i, ev in enumerate(follower_events, 1):
            date_fmt = _format_date_short(ev.get("date", ""), ev.get("time", ""), _event_year(ev))
            event_name = str(ev.get("event_name", "")).strip() or "フォロワー別グルコン"
            lines.append(f"{_num(i)}開催日：{date_fmt}")
            lines.append(f"イベント名：{event_name}")
            lines.append("")
        lines.append("")

    # その他ジャンル（未分類イベントがある場合のみ、最上部に表示）
    if other:
        for ev in other:
            date_fmt = _format_date_short(ev.get("date", ""), ev.get("time", ""), _event_year(ev))
            event_name = str(ev.get("event_name", "")).strip() or "イベント名未設定"
            # 予定名がすでに【】で始まる場合は、その表記をそのまま見出しに使う。
            heading = event_name if event_name.startswith("【") else f"【{event_name}】"
            lines.append(f"## {heading}")
            lines.append(f"開催日：{date_fmt}")
            lines.append("")
        lines.append("")

    # 通常オン会・万垢生限定オン会（日付順で一つの項目にまとめる）
    if online_events:
        lines.append("## 【オン会】")
        lines.append("")
        for i, ev in enumerate(online_events, 1):
            et = ev.get("event_type", "")
            event_label = "万垢生限定オン会" if "万垢" in et else "SnsClubオン会"
            date_fmt = _format_date_short(ev.get("date", ""), ev.get("time", ""), _event_year(ev))
            lines.append(f"{_num(i)}{event_label}")
            lines.append(f"開催日：{date_fmt}")
            lines.append("")
        lines.append("")

    # 初心者ツール相談会は、複数日程を一つの項目にまとめる。
    if beginner_events:
        lines.append("## 【初心者ツール相談会】")
        lines.append("")
        lines.append("※こちらは事前予約制となります。下記リンクよりご予約の上ご参加ください🙇🏻‍♀️")
        lines.append("")
        # Discordでそのまま自動リンクになるよう、Markdownリンクやエスケープを付けずURLだけを貼る。
        lines.append(
            "https://liff.line.me/2001359303-6EmGr8rA/landing?follow=%40065bwadm&lp=h1lWbX&liff_id=2001359303-6EmGr8rA"
        )
        lines.append("")
        for i, ev in enumerate(beginner_events, 1):
            date_fmt = _format_date_short(ev.get("date", ""), ev.get("time", ""), _event_year(ev))
            lines.append(f"{_num(i)}開催日：{date_fmt}")
            lines.append("")
        lines.append("")

    # 特別講義（あれば）
    if special:
        special = sort_by_date(special)
        lines.append("## 【特別講義】")
        lines.append("")
        for i, ev in enumerate(special, 1):
            date_fmt = _format_date_long(ev.get("date", ""), ev.get("time", ""), _event_year(ev))
            lines.append(f"{_num(i)}開催日：{date_fmt}")
            lines.append(f"講師：{ev.get('teacher_name', '')}")
            if ev.get("instagram_url"):
                lines.append(ev["instagram_url"].rstrip("/"))
            lines.append("")
        lines.append("")

    # 講師対談
    lines.append("## 【講師対談】")
    lines.append("")
    if instructor:
        for ev in instructor:
            date_fmt = _format_date_long(ev.get("date", ""), ev.get("time", ""), _event_year(ev))
            lines.append(f"開催日：{date_fmt}")
            lines.append(f"講師：{ev.get('teacher_name', '')}")
            if ev.get("instagram_url"):
                lines.append(ev["instagram_url"].rstrip("/"))
            lines.append("")
    else:
        lines.append("（今月の予定はありません）")
        lines.append("")
    lines.append("")

    # 生徒対談
    lines.append("## 【生徒対談】")
    lines.append("")
    if student:
        for i, ev in enumerate(student, 1):
            date_fmt = _format_date_long(ev.get("date", ""), ev.get("time", ""), _event_year(ev))
            lines.append(f"{_num(i)}開催日：{date_fmt}")
            lines.append(str(ev.get("teacher_name", "")))
            if ev.get("instagram_url"):
                lines.append(ev["instagram_url"].rstrip("/"))
            lines.append("")
    else:
        lines.append("（今月の予定はありません）")
        lines.append("")
    lines.append("")

    # ジャンル特化グルコン（ジャンルごとにまとめ、日付順）
    lines.append("## 【ジャンル特化グルコン】")
    lines.append("")

    if genre_events:
        by_genre: Dict[str, List[Dict]] = {}
        genre_order: List[str] = []  # 最初に出た順を保持（育児・子育ては「育児」に統一）
        for ev in genre_events:
            g = ev.get("genre", "") or "その他"
            g_key = _genre_base(g) or _EMOJI_STRIP_RE.sub("", str(g)).replace("ジャンル", "").strip()
            if not g_key:
                g_key = "その他"
            if g_key not in by_genre:
                by_genre[g_key] = []
                genre_order.append(g_key)
            by_genre[g_key].append(ev)

        for g_key in genre_order:
            group = sort_by_date(by_genre[g_key])
            raw_genre = group[0].get("genre", "") or g_key
            emoji = _genre_emoji(raw_genre)
            label = _genre_display_name(raw_genre) or f"{g_key}ジャンル"
            lines.append(f"## {emoji}{label}")
            lines.append("")
            for i, ev in enumerate(group, 1):
                date_fmt = _format_date_short(ev.get("date", ""), ev.get("time", ""), _event_year(ev))
                lines.append(f"{_num(i)}開催日：{date_fmt}")
                lines.append(f"講師：{ev.get('teacher_name', '')}")
                if ev.get("instagram_url"):
                    lines.append(ev["instagram_url"].rstrip("/"))
                lines.append("")
            lines.append("")
    else:
        lines.append("（今月の予定はありません）")
        lines.append("")

    return "\n".join(lines).strip()
