#!/usr/bin/env python3
from __future__ import annotations

"""
GoogleカレンダーAPI連携モジュール

予定を自動取得し、告知文生成用のevent_data形式に変換します。
"""

import re
from datetime import datetime, date, timedelta, timezone
from typing import Dict, List, Optional, Any, Tuple

try:
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import Flow
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    GOOGLE_API_AVAILABLE = True
except ImportError:
    GOOGLE_API_AVAILABLE = False


SCOPES = [
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.file",
]


def _get_flow(redirect_uri: str, client_id: str = None, client_secret: str = None):
    if not GOOGLE_API_AVAILABLE:
        return None
    client_id = client_id or _get_client_id()
    client_secret = client_secret or _get_client_secret()
    if not client_id or not client_secret:
        return None
    return Flow.from_client_config(
        {
            "web": {
                "client_id": client_id,
                "client_secret": client_secret,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": [redirect_uri],
            }
        },
        scopes=SCOPES,
        redirect_uri=redirect_uri,
    )


def _get_client_id() -> Optional[str]:
    try:
        import streamlit as st
        return st.secrets.get("GOOGLE_CLIENT_ID")
    except Exception:
        pass
    return None


def _get_client_secret() -> Optional[str]:
    try:
        import streamlit as st
        return st.secrets.get("GOOGLE_CLIENT_SECRET")
    except Exception:
        pass
    return None


def get_authorization_url(redirect_uri: str) -> Optional[Tuple[str, str, Optional[str]]]:
    if not GOOGLE_API_AVAILABLE:
        return None
    flow = _get_flow(redirect_uri)
    if flow is None:
        return None
    auth_url, state = flow.authorization_url(
        access_type="offline",
        include_granted_scopes="true",
        prompt="consent",
    )
    return auth_url, state, getattr(flow, "code_verifier", None)


def exchange_code_for_credentials(
    redirect_uri: str,
    code: str,
    state: Optional[str] = None,
    code_verifier: Optional[str] = None,
) -> Optional[Credentials]:
    if not GOOGLE_API_AVAILABLE:
        return None
    flow = _get_flow(redirect_uri)
    if flow is None:
        return None
    flow.fetch_token(code=code, state=state, code_verifier=code_verifier)
    return flow.credentials


def credentials_to_dict(creds: "Credentials") -> Dict:
    return {
        "token": creds.token,
        "refresh_token": getattr(creds, "refresh_token", None),
        "token_uri": creds.token_uri,
        "client_id": creds.client_id,
        "client_secret": creds.client_secret,
        "scopes": creds.scopes,
    }


def dict_to_credentials(d: Dict) -> Optional["Credentials"]:
    if not GOOGLE_API_AVAILABLE or not d:
        return None
    return Credentials(
        token=d.get("token"),
        refresh_token=d.get("refresh_token"),
        token_uri=d.get("token_uri", "https://oauth2.googleapis.com/token"),
        client_id=d.get("client_id"),
        client_secret=d.get("client_secret"),
        scopes=d.get("scopes", SCOPES),
    )


def refresh_credentials_if_needed(creds: "Credentials") -> tuple:
    """
    トークンが期限切れの場合は更新する。
    戻り値: (creds, 更新された辞書 or None)。
    辞書が返った場合は session_state を更新すること。
    """
    if not GOOGLE_API_AVAILABLE or creds is None:
        return (creds, None)
    try:
        from google.auth.transport.requests import Request
        if creds.expired and getattr(creds, "refresh_token", None):
            creds.refresh(Request())
            return (creds, credentials_to_dict(creds))
    except Exception:
        pass
    return (creds, None)


def get_calendar_service(credentials: "Credentials"):
    if not GOOGLE_API_AVAILABLE:
        return None
    return build("calendar", "v3", credentials=credentials)


def fetch_spreadsheet_values(
    credentials: "Credentials",
    spreadsheet_id: str,
    range_name: str,
) -> List[List[Any]]:
    """非公開Googleスプレッドシートの指定範囲を取得する。"""
    if not GOOGLE_API_AVAILABLE:
        return []
    service = build("sheets", "v4", credentials=credentials)
    result = (
        service.spreadsheets()
        .values()
        .get(spreadsheetId=spreadsheet_id, range=range_name)
        .execute()
    )
    return result.get("values", [])


def fetch_calendar_list(credentials: "Credentials") -> List[Dict]:
    """
    アクセス可能なカレンダー一覧を取得する。
    戻り値: [{"id": "primary", "summary": "メイン"}, ...]
    """
    if not GOOGLE_API_AVAILABLE:
        return []
    try:
        service = get_calendar_service(credentials)
        if service is None:
            return []
        result = service.calendarList().list().execute()
        items = result.get("items", [])
        return [{"id": it.get("id", ""), "summary": it.get("summary", it.get("id", ""))} for it in items]
    except HttpError as e:
        raise e
    except Exception:
        return []


def fetch_upcoming_events(
    credentials: "Credentials",
    calendar_id: str = "primary",
    max_results: int = 250,
    days_ahead: int = 31,
    start_date: Optional[date] = None,
) -> List[Dict]:
    """
    指定期間の予定を取得する。
    start_date を指定した場合、その日の 0:00 UTC から days_ahead 日分を取得する。
    指定しない場合は「今」から days_ahead 日分。
    """
    if not GOOGLE_API_AVAILABLE:
        return []
    try:
        service = get_calendar_service(credentials)
        if service is None:
            return []
        now = datetime.now(timezone.utc)
        if start_date is not None:
            range_start = datetime(
                start_date.year, start_date.month, start_date.day,
                0, 0, 0, tzinfo=timezone.utc,
            )
        else:
            range_start = now
        time_min = range_start.isoformat().replace("+00:00", "Z")
        time_max = (range_start + timedelta(days=days_ahead)).isoformat().replace("+00:00", "Z")
        events_result = (
            service.events()
            .list(
                calendarId=calendar_id,
                timeMin=time_min,
                timeMax=time_max,
                maxResults=max_results,
                singleEvents=True,
                orderBy="startTime",
            )
            .execute()
        )
        return events_result.get("items", [])
    except HttpError as e:
        raise e
    except Exception:
        return []


def _extract_instagram_from_description(description: str) -> str:
    """InstagramのURLのみ抽出（Zoomリンクは含めない。Zoomリンクの手前で区切る）"""
    if not description:
        return ""
    # Zoomリンク／Zoomの記述より手前だけを使う（InstagramとZoomが繋がっている場合対策）
    head = description
    for sep in ("Zoomリンク", "Zoomリンク：", "Zoomのリンク", "Zoom "):
        if sep in description:
            head = description.split(sep)[0]
            break
    # instagram.com のURLのみ（www あり/なし両対応。空白・タグ・Zoomで止める）
    match = re.search(r"https?://(?:www\.)?instagram\.com/[^\s<>\"'/]+", head, re.I)
    if match:
        url = match.group(0).rstrip("/").rstrip(")")
        return url
    match = re.search(r"Instagram[リンク：:\s]*(https?://(?:www\.)?instagram\.com/[^\s<>\"'/]+)", head, re.I)
    if match:
        return match.group(1).strip().rstrip("/").rstrip(")")
    return ""


def _extract_instagram_display_name(description: str, instagram_url: str = "") -> str:
    """説明文のHTML <a href="instagram...">表示名</a> から表示名を抽出。リンクテキストがURLの場合は使わずユーザー名を返す"""
    if description:
        # <a ... href="...instagram...">表示名</a> の表示名部分を取得
        match = re.search(r'<a[^>]*href="[^"]*instagram[^"]*"[^>]*>([^<]+)</a>', description, re.I)
        if match:
            text = match.group(1).strip()
            # リンクテキストがURLそのもの（名前ではない）の場合は表示名として使わない
            if not text or "instagram.com" in text or text.startswith("http"):
                pass  # フォールバックへ
            else:
                return text
    # プレーンテキストのみ、またはリンクがURLのとき：Instagram URL のユーザー名部分を返す
    if instagram_url:
        m = re.search(r"instagram\.com/([^/?\s]+)", instagram_url, re.I)
        if m:
            return m.group(1).strip()
    return ""


def _format_date_time(start: Dict) -> tuple:
    if "dateTime" in start:
        dt_str = start["dateTime"]
        try:
            if "T" in dt_str:
                dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
                return (f"{dt.month}/{dt.day}", f"{dt.hour:02d}:{dt.minute:02d}")
        except Exception:
            pass
    if "date" in start:
        try:
            dt = datetime.strptime(start["date"], "%Y-%m-%d")
            return (f"{dt.month}/{dt.day}", "00:00")
        except Exception:
            pass
    return ("", "")


def api_event_to_event_data(api_event: Dict, parse_event_name_fn) -> Dict[str, Any]:
    summary = api_event.get("summary", "")
    description = api_event.get("description", "") or ""
    start = api_event.get("start", {})

    event_data = {}
    if summary and parse_event_name_fn:
        parsed = parse_event_name_fn(summary)
        event_data.update(parsed)

    date_str, time_str = _format_date_time(start)
    event_data["date"] = date_str
    event_data["time"] = time_str
    # 配信日を「2027/1/4」のように年付きで出すため、開催年も保持する。
    start_text = str(start.get("dateTime") or start.get("date") or "")
    if re.match(r"\d{4}-", start_text):
        event_data["_year"] = int(start_text[:4])

    instagram_url = _extract_instagram_from_description(description)
    if instagram_url:
        event_data["instagram_url"] = instagram_url
    else:
        event_data["instagram_url"] = event_data.get("instagram_url", "")

    # 講師名：予定名（タイトル）にある名前を優先。予定名にない場合のみ説明文の表示名またはInstagramのユーザー名を使う
    if not event_data.get("teacher_name"):
        display_name = _extract_instagram_display_name(description, instagram_url)
        if display_name:
            event_data["teacher_name"] = display_name
        elif event_data.get("instagram_url"):
            fallback = _extract_instagram_display_name("", event_data["instagram_url"])
            if fallback:
                event_data["teacher_name"] = fallback

    event_data["_raw_summary"] = summary
    event_data["_raw_description"] = description[:200] if description else ""

    return event_data
