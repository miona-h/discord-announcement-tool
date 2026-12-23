#!/usr/bin/env python3
"""
Discordオンラインイベント配信文章 自動生成ツール - Web版

使い方:
    streamlit run app.py
"""

import streamlit as st
import sys
import os
import csv
import hashlib
import io
import base64
import json
import re
import time
import urllib.request
import urllib.parse
from datetime import date, datetime
from zoneinfo import ZoneInfo
from PIL import Image
try:
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaIoBaseDownload, MediaIoBaseUpload
    GOOGLE_DRIVE_LIBRARY_AVAILABLE = True
except ImportError:
    GOOGLE_DRIVE_LIBRARY_AVAILABLE = False

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from parse_calendar import parse_event_name
from generate_announcement import AnnouncementGenerator
from monthly_overview import build_monthly_overview
from calendar_image import (
    DEFAULT_CATEGORY_STYLES,
    GRADIENT_DIRECTIONS,
    calendar_event_hit_at_point,
    instagram_username,
    classify_event,
    event_display_text,
    fetch_instagram_profile_image,
    generate_calendar_image,
)
from config import CALENDAR_EXCLUDE_TITLES
try:
    from live_textarea_component import live_textarea
    LIVE_TEXTAREA_AVAILABLE = True
except Exception:
    LIVE_TEXTAREA_AVAILABLE = False
try:
    from paste_image_component import paste_image
    PASTE_IMAGE_AVAILABLE = True
except Exception:
    PASTE_IMAGE_AVAILABLE = False
try:
    from calendar_drag_component import calendar_drag_preview
    CALENDAR_DRAG_AVAILABLE = True
except Exception:
    CALENDAR_DRAG_AVAILABLE = False
from google.oauth2.credentials import Credentials

APP_DIR = os.path.dirname(os.path.abspath(__file__))
TEMPLATE_CSV_PATH = os.path.join(APP_DIR, "templates", "templates.csv")
TEMPLATE_CSV_FIELDS = [
    "event_type", "template", "channels", "match_keywords", "delivery_time", "delivery_day"
]
TEMPLATE_SHEET_URL = "https://docs.google.com/spreadsheets/d/1d2BkB9xIQZnFVdiV7Bk-x3S2yA7XAmAgUPa79iLJrTo/edit?usp=sharing"
TEMPLATE_SHEET_ID = "1d2BkB9xIQZnFVdiV7Bk-x3S2yA7XAmAgUPa79iLJrTo"
TEMPLATE_SHEET_GID = "0"
TEMPLATE_SHEET_RANGE = "テンプレート!A:F"
CALENDAR_ASSET_DIR = os.path.join(APP_DIR, "calendar_assets")
CALENDAR_IMAGE_LIBRARY_DIR = os.path.join(CALENDAR_ASSET_DIR, "image_library")
CALENDAR_IMAGE_LIBRARY_LIMIT = 300
CALENDAR_IMAGE_LIBRARY_DRIVE_FOLDER = "SnsClub カレンダー画像ライブラリ"
CALENDAR_IMAGE_LIBRARY_DRIVE_PREFIX = "gdrive://"
try:
    with open(os.path.join(APP_DIR, "calendar_image.py"), "rb") as renderer_file:
        CALENDAR_RENDERER_VERSION = hashlib.sha1(renderer_file.read()).hexdigest()[:12]
except OSError:
    CALENDAR_RENDERER_VERSION = "unavailable"

# 予定ごとの背景設定。名前はセッションキー（calendar_saved_<name>_...）に使う。
# other_color は既存の保存キーと互換。
BACKGROUND_SETTING_FIELDS = {
    "other_color": "_calendar_background_color",
    "other_color2": "_calendar_background_color2",
    "bg_style": "_calendar_background_style",
    "bg_direction": "_calendar_gradient_direction",
    "apply_day_bg": "_calendar_apply_day_background",
}
BACKGROUND_SETTING_NAMES = tuple(BACKGROUND_SETTING_FIELDS)
BACKGROUND_STYLE_OPTIONS = ["単色", "グラデーション"]
# 文字（濃紺）が読みやすい明るめの組み合わせ。
GRADIENT_PRESETS = {
    "カスタム": None,
    "ゴールド": ("#FFF6C9", "#E9B44C"),
    "ローズゴールド": ("#FFF0EA", "#E8A2A2"),
    "シャンパン": ("#FFFDF5", "#E6D3A3"),
    "サクラ": ("#FFF0F6", "#F9A8D4"),
    "ラベンダー": ("#F5EEFF", "#B79CF0"),
    "オーロラ": ("#D9FFF4", "#A5B8FF"),
    "スカイ": ("#EAF6FF", "#7CC0F5"),
    "ミント": ("#F0FFF7", "#86E3B8"),
    "サンセット": ("#FFF1D6", "#FF9E8A"),
}


def background_defaults() -> dict:
    return {
        "other_color": DEFAULT_CATEGORY_STYLES["その他"],
        "other_color2": "#FFFFFF",
        "bg_style": "単色",
        "bg_direction": "斜め",
        "apply_day_bg": False,
    }

try:
    from streamlit_oauth import OAuth2Component
    STREAMLIT_OAUTH_AVAILABLE = True
except Exception:
    STREAMLIT_OAUTH_AVAILABLE = False

try:
    from streamlit_image_coordinates import streamlit_image_coordinates
    IMAGE_COORDINATES_AVAILABLE = True
except ImportError:
    IMAGE_COORDINATES_AVAILABLE = False

# Googleカレンダー連携（オプション）。補助関数が1つ古くても連携全体を非表示にしない。
GOOGLE_API_IMPORT_ERROR = ""
try:
    import google_calendar_client as _google_calendar_client

    GOOGLE_API_AVAILABLE = _google_calendar_client.GOOGLE_API_AVAILABLE
    get_authorization_url = _google_calendar_client.get_authorization_url
    exchange_code_for_credentials = _google_calendar_client.exchange_code_for_credentials
    credentials_to_dict = _google_calendar_client.credentials_to_dict
    dict_to_credentials = _google_calendar_client.dict_to_credentials
    refresh_credentials_if_needed = _google_calendar_client.refresh_credentials_if_needed
    fetch_calendar_list = _google_calendar_client.fetch_calendar_list
    fetch_upcoming_events = _google_calendar_client.fetch_upcoming_events
    api_event_to_event_data = _google_calendar_client.api_event_to_event_data

    if hasattr(_google_calendar_client, "fetch_spreadsheet_values"):
        fetch_spreadsheet_values = _google_calendar_client.fetch_spreadsheet_values
    else:
        # google_calendar_client.py が古い版で上書きされても、テンプレート同期を止めない。
        def fetch_spreadsheet_values(credentials, spreadsheet_id, range_name):
            from googleapiclient.discovery import build as _build_google_service

            result = (
                _build_google_service("sheets", "v4", credentials=credentials)
                .spreadsheets().values()
                .get(spreadsheetId=spreadsheet_id, range=range_name)
                .execute()
            )
            return result.get("values", [])
except Exception as exc:
    GOOGLE_API_AVAILABLE = False
    GOOGLE_API_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"


st.set_page_config(
    page_title="Discord告知文生成ツール",
    page_icon="📢",
    layout="wide",
)

st.title("📢 Discord告知文 自動生成ツール")
st.caption("SnsClubオンラインイベント用の告知文章を生成します")

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_SCOPE_LIST = [
    "openid",
    "email",
    "profile",
    "https://www.googleapis.com/auth/calendar",
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/spreadsheets.readonly",
    "https://www.googleapis.com/auth/drive.file",
]
GOOGLE_SCOPE_STR = " ".join(GOOGLE_SCOPE_LIST)


@st.cache_data(ttl=86400, show_spinner=False)
def _cached_instagram_profile_image(instagram_url: str):
    """取得できたInstagram画像だけを1日キャッシュする（失敗は次回また試す）。"""
    data = fetch_instagram_profile_image(instagram_url)
    if not data:
        raise LookupError("instagram image unavailable")
    return data


def _save_calendar_asset(category: str, uploaded_file) -> str:
    """アップロード画像を再利用用の履歴に保存する。"""
    data = uploaded_file.getvalue()
    if not data:
        return ""
    os.makedirs(CALENDAR_ASSET_DIR, exist_ok=True)
    original = os.path.basename(uploaded_file.name or "image.png")
    safe_name = re.sub(r"[^0-9A-Za-zぁ-んァ-ン一-鿿._-]+", "_", original)
    digest = hashlib.sha256(data).hexdigest()[:12]
    filename = f"{category}__{digest}__{safe_name}"
    path = os.path.join(CALENDAR_ASSET_DIR, filename)
    if not os.path.exists(path):
        with open(path, "wb") as f:
            f.write(data)
    return path


def _list_calendar_assets(category: str) -> list[tuple[str, str]]:
    if not os.path.isdir(CALENDAR_ASSET_DIR):
        return []
    prefix = f"{category}__"
    assets = []
    for filename in sorted(os.listdir(CALENDAR_ASSET_DIR), reverse=True):
        if not filename.startswith(prefix):
            continue
        path = os.path.join(CALENDAR_ASSET_DIR, filename)
        if not os.path.isfile(path):
            continue
        parts = filename.split("__", 2)
        label = parts[2] if len(parts) == 3 else filename
        assets.append((label, path))
    return assets


def _read_saved_asset(path: str) -> bytes:
    if str(path or "").startswith(CALENDAR_IMAGE_LIBRARY_DRIVE_PREFIX):
        file_id = str(path)[len(CALENDAR_IMAGE_LIBRARY_DRIVE_PREFIX):]
        cache = st.session_state.setdefault("_drive_image_bytes_cache", {})
        if file_id in cache:
            return cache[file_id]
        try:
            service = _get_image_library_drive_service()
            if service is None:
                return b""
            output = io.BytesIO()
            downloader = MediaIoBaseDownload(output, service.files().get_media(fileId=file_id))
            done = False
            while not done:
                _, done = downloader.next_chunk()
            data = output.getvalue()
            if len(cache) >= 60:
                cache.pop(next(iter(cache)))
            cache[file_id] = data
            return data
        except Exception:
            return b""
    try:
        with open(path, "rb") as f:
            return f.read()
    except OSError:
        return b""


def _get_image_library_drive_service():
    if not GOOGLE_DRIVE_LIBRARY_AVAILABLE or "google_credentials" not in st.session_state:
        return None
    try:
        credentials = dict_to_credentials(st.session_state["google_credentials"])
        credentials, refreshed = refresh_credentials_if_needed(credentials)
        if refreshed:
            st.session_state["google_credentials"] = credentials_to_dict(credentials)
        return build("drive", "v3", credentials=credentials, cache_discovery=False)
    except Exception:
        return None


def _image_library_drive_scope_granted() -> bool:
    scopes = st.session_state.get("google_credentials", {}).get("scopes", [])
    return "https://www.googleapis.com/auth/drive.file" in scopes


def _get_image_library_drive_folder(service) -> str:
    query = (
        "mimeType='application/vnd.google-apps.folder' and trashed=false and "
        "appProperties has { key='snsclub_calendar_library' and value='1' }"
    )
    files = service.files().list(q=query, spaces="drive", fields="files(id)", pageSize=1).execute().get("files", [])
    if files:
        return files[0]["id"]
    metadata = {
        "name": CALENDAR_IMAGE_LIBRARY_DRIVE_FOLDER,
        "mimeType": "application/vnd.google-apps.folder",
        "appProperties": {"snsclub_calendar_library": "1"},
    }
    return service.files().create(body=metadata, fields="id").execute()["id"]


def _invalidate_image_library_cache() -> None:
    st.session_state.pop("_drive_library_list_cache", None)


def _normalize_library_image(data: bytes) -> tuple[bytes, str]:
    """画像を検証し、長辺1200px以内へ縮小してメタデータを除去する。"""
    if len(data) > 15 * 1024 * 1024:
        raise ValueError("画像は15MB以下にしてください。")
    with Image.open(io.BytesIO(data)) as source:
        source.load()
        if source.format not in {"PNG", "JPEG", "WEBP"}:
            raise ValueError("PNG・JPG・WEBP画像のみ登録できます。")
        image = source.convert("RGBA")
        image.thumbnail((1200, 1200), Image.Resampling.LANCZOS)
        has_alpha = image.getextrema()[3][0] < 255
        output = io.BytesIO()
        if has_alpha:
            image.save(output, format="PNG", optimize=True)
            extension = "png"
        else:
            rgb = Image.new("RGB", image.size, "white")
            rgb.paste(image, mask=image.getchannel("A"))
            rgb.save(output, format="JPEG", quality=88, optimize=True, progressive=True)
            extension = "jpg"
        return output.getvalue(), extension


def _list_image_library(force: bool = False) -> list[tuple[str, str]]:
    """Drive上の共通画像ライブラリを最終使用日時の新しい順で返す。"""
    cached = st.session_state.get("_drive_library_list_cache")
    if not force and cached and time.monotonic() - cached["at"] < 30:
        return cached["assets"]
    service = _get_image_library_drive_service()
    if service is not None and _image_library_drive_scope_granted():
        try:
            folder_id = _get_image_library_drive_folder(service)
            query = f"'{folder_id}' in parents and trashed=false"
            files = service.files().list(
                q=query, spaces="drive", orderBy="modifiedTime desc",
                pageSize=CALENDAR_IMAGE_LIBRARY_LIMIT,
                fields="files(id,name,modifiedTime,appProperties)",
            ).execute().get("files", [])
            assets = []
            icon_memory = {}
            for item in files:
                name = item.get("name", "image")
                label = name.split("__", 1)[-1]
                reference = f"{CALENDAR_IMAGE_LIBRARY_DRIVE_PREFIX}{item['id']}"
                assets.append((label, reference))
                properties = item.get("appProperties") or {}
                for prop, value in properties.items():
                    if prop not in ICON_MEMORY_PROPERTIES and not prop.startswith("kind_"):
                        continue
                    if value and (prop, value) not in icon_memory:  # 新しい順なので最初が最新
                        icon_memory[(prop, value)] = reference
            st.session_state["_drive_library_list_cache"] = {
                "at": time.monotonic(), "assets": assets, "icon_memory": icon_memory,
            }
            return assets
        except Exception:
            pass
    if not os.path.isdir(CALENDAR_IMAGE_LIBRARY_DIR):
        return []
    assets = []
    for filename in os.listdir(CALENDAR_IMAGE_LIBRARY_DIR):
        path = os.path.join(CALENDAR_IMAGE_LIBRARY_DIR, filename)
        if not os.path.isfile(path):
            continue
        parts = filename.split("__", 1)
        label = parts[1] if len(parts) == 2 else filename
        assets.append((label, path))
    assets.sort(key=lambda item: os.path.getmtime(item[1]), reverse=True)
    return assets[:CALENDAR_IMAGE_LIBRARY_LIMIT]


def _save_image_library_asset(uploaded_file) -> tuple[str, str]:
    """画像をGoogle Driveへ保存する。正規化後の同一画像は再利用する。"""
    data = uploaded_file.getvalue()
    if not data:
        return "", "画像データが空です。"
    service = _get_image_library_drive_service()
    if service is None or not _image_library_drive_scope_granted():
        return "", "Google連携をやり直して、Google Driveへのアクセスを許可してください。"
    try:
        assets = _list_image_library()
        normalized, extension = _normalize_library_image(data)
        digest = hashlib.sha256(normalized).hexdigest()[:24]
        folder_id = _get_image_library_drive_folder(service)
        query = (
            f"'{folder_id}' in parents and trashed=false and "
            f"appProperties has {{ key='sha256' and value='{digest}' }}"
        )
        existing = service.files().list(q=query, spaces="drive", fields="files(id)", pageSize=1).execute().get("files", [])
        if existing:
            reference = f"{CALENDAR_IMAGE_LIBRARY_DRIVE_PREFIX}{existing[0]['id']}"
            _touch_image_library_asset(reference)
            return reference, ""
        if len(assets) >= CALENDAR_IMAGE_LIBRARY_LIMIT:
            return "", f"画像ライブラリは最大{CALENDAR_IMAGE_LIBRARY_LIMIT}件です。不要な画像を削除してください。"
        original = os.path.basename(uploaded_file.name or f"image.{extension}")
        safe_name = re.sub(r"[^0-9A-Za-zぁ-んァ-ン一-鿿._-]+", "_", original)
        metadata = {
            "name": f"{digest}__{safe_name}", "parents": [folder_id],
            "appProperties": {"sha256": digest, "snsclub_calendar_image": "1"},
        }
        media = MediaIoBaseUpload(io.BytesIO(normalized), mimetype=f"image/{'jpeg' if extension == 'jpg' else extension}", resumable=False)
        file_id = service.files().create(body=metadata, media_body=media, fields="id").execute()["id"]
        cache = st.session_state.setdefault("_drive_image_bytes_cache", {})
        cache[file_id] = normalized
        _invalidate_image_library_cache()
        return f"{CALENDAR_IMAGE_LIBRARY_DRIVE_PREFIX}{file_id}", ""
    except Exception as e:
        return "", f"Google Driveへの保存に失敗しました: {e}"


ICON_MEMORY_PROPERTIES = ("instagram_user", "teacher_name")
EVENT_IMAGE_NONE = "__none__"  # 「画像なし（記憶も使わない）」を表す保存値


def normalize_teacher_name(name: str) -> str:
    """講師名を照合用に正規化する（空白・敬称・記号を除去）。"""
    text = re.sub(r"[\s　]+", "", str(name or ""))
    text = re.sub(r"^[【\[（(].*?[】\]）)]", "", text)  # 先頭の【ジャンル】を除く
    text = re.sub(r"(講師|先生|さん|様)$", "", text)
    text = text.strip("・:：-_ ").lower()
    if not text or "instagram.com" in text or text.startswith("http"):
        return ""
    return text[:30]  # Driveのメタデータ上限に収める


PREFECTURES = (
    "北海道 青森 岩手 宮城 秋田 山形 福島 茨城 栃木 群馬 埼玉 千葉 東京 神奈川 新潟 富山 石川 福井 山梨 長野 "
    "岐阜 静岡 愛知 三重 滋賀 京都 大阪 兵庫 奈良 和歌山 鳥取 島根 岡山 広島 山口 徳島 香川 愛媛 高知 福岡 "
    "佐賀 長崎 熊本 大分 宮崎 鹿児島 沖縄 札幌 仙台 横浜 名古屋 神戸 博多 天神 梅田 難波 渋谷 新宿 池袋 銀座 表参道"
).split()
OFFLINE_WORDS = ("オフ会", "忘年会", "新年会", "懇親会", "交流会", "飲み会", "ランチ会")
# 講師がいない定例イベント（予定の種類ごとに画像を記憶する）
EVENT_KIND_WORDS = (
    ("万垢オン会", ("万垢", "オン会")),
    ("オン会", ("オン会",)),
    ("マネーセミナー", ("マネーセミナー",)),
    ("アイレポート", ("アイレポート",)),
)


def _offline_region(text: str) -> str:
    """「@東京」「＠大阪府」や地名から開催地域を取り出す。"""
    match = re.search(r"[@＠]\s*([^\s@＠【】\[\]()（）、,・/]+)", text)
    region = match.group(1) if match else ""
    if not region:
        region = next((name for name in PREFECTURES if name in text), "")
    if len(region) > 2 and region[-1] in "都府県市" and region != "京都":
        region = region[:-1]
    return region[:12]


def event_memory_kind(event: dict) -> str:
    """オン会・オフ会（地域別）・マネーセミナー等、講師ではなく種類で画像を決める予定の種類名。"""
    text = re.sub(r"[\s　]+", "", " ".join(
        str(event.get(key, "") or "") for key in ("_raw_summary", "event_name", "event_type")
    ))
    for kind, words in EVENT_KIND_WORDS:
        if all(word in text for word in words):
            return kind
    has_location_mark = bool(re.search(r"[@＠]", text))
    if any(word in text for word in OFFLINE_WORDS) or has_location_mark:
        region = _offline_region(text)
        if region:
            return f"オフ会（{region}）"
        if any(word in text for word in OFFLINE_WORDS):
            return "オフ会"
    return ""


def _kind_property(kind: str) -> str:
    # Driveのメタデータのキーは英数字にしておく（種類名はハッシュ化）
    return "kind_" + hashlib.sha1(kind.encode("utf-8")).hexdigest()[:12]


def event_icon_memory_labels(event: dict) -> list[str]:
    kind = event_memory_kind(event)
    if kind:
        return [f"「{kind}」の予定"]
    labels = []
    for prop, value in event_icon_memory_keys(event):
        labels.append(f"@{value}" if prop == "instagram_user" else f"講師名「{value}」")
    return labels


def event_icon_memory_keys(event: dict) -> list[tuple[str, str]]:
    """予定から記憶照合用のキーを取り出す。

    オン会・オフ会などの種類で決まる予定は種類ごと（オフ会は地域ごと）、
    それ以外はInstagramアカウント → 講師名 の順。
    """
    kind = event_memory_kind(event)
    if kind:
        return [(_kind_property(kind), "1")]
    keys = []
    username = instagram_username(event.get("instagram_url", "") or "")
    if username:
        keys.append(("instagram_user", username))
    teacher = normalize_teacher_name(event.get("teacher_name", "") or "")
    if teacher:
        keys.append(("teacher_name", teacher))
    return keys


def _icon_memory_map() -> dict:
    """{(プロパティ名, 値): 画像パス} の対応表。Drive上の記憶＋この画面で選んだもの。"""
    _list_image_library()
    mapping = dict((st.session_state.get("_drive_library_list_cache") or {}).get("icon_memory") or {})
    mapping.update(st.session_state.get("_icon_memory_local") or {})
    return mapping


def remembered_event_image(event: dict, mapping: dict):
    """Instagramアカウント → 講師名 の順で記憶済みの画像を探す。"""
    for memory_key in event_icon_memory_keys(event):
        if memory_key in mapping:
            return mapping[memory_key]
    return None


def _remember_event_image(event: dict, path: str) -> None:
    """予定に選んだ画像を、その講師（Instagramアカウント・講師名）のアイコンとして記憶する。"""
    memory_keys = event_icon_memory_keys(event)
    if not memory_keys or not path or path == EVENT_IMAGE_NONE:
        return
    local = st.session_state.setdefault("_icon_memory_local", {})
    for memory_key in memory_keys:
        local[memory_key] = path
    if not str(path).startswith(CALENDAR_IMAGE_LIBRARY_DRIVE_PREFIX):
        return
    service = _get_image_library_drive_service()
    if service is None:
        return
    try:
        file_id = str(path)[len(CALENDAR_IMAGE_LIBRARY_DRIVE_PREFIX):]
        folder_id = _get_image_library_drive_folder(service)
        for prop, value in memory_keys:
            safe_value = value.replace("\\", "").replace("'", "")
            query = (
                f"'{folder_id}' in parents and trashed=false and "
                f"appProperties has {{ key='{prop}' and value='{safe_value}' }}"
            )
            old_files = service.files().list(
                q=query, spaces="drive", fields="files(id)", pageSize=20
            ).execute().get("files", [])
            for old in old_files:
                if old["id"] != file_id:
                    service.files().update(fileId=old["id"], body={"appProperties": {prop: None}}).execute()
        service.files().update(
            fileId=file_id, body={"appProperties": dict(memory_keys)}
        ).execute()
        _invalidate_image_library_cache()
    except Exception:
        pass


# ---- カレンダー編集履歴（月ごとの編集内容をDriveに保存し、次回続きから編集） ----
CALENDAR_HISTORY_DRIVE_FOLDER = "SnsClub カレンダー編集履歴"
CALENDAR_HISTORY_LOCAL_DIR = os.path.join(CALENDAR_ASSET_DIR, "history")


def _calendar_history_state(year: int, month: int) -> dict:
    """保存対象（確定済みの設定）のセッション値だけを集める。"""
    pattern = re.compile(
        rf"^(calendar_saved_[a-z0-9_]+|calendar_event_library_path)_{int(year)}_{int(month)}_[0-9a-f]{{16}}$"
    )
    return {
        key: value for key, value in st.session_state.items()
        if isinstance(key, str) and pattern.match(key)
        and (value is None or isinstance(value, (str, int, float, bool)))
    }


def _calendar_history_name(year: int, month: int, extension: str) -> str:
    return f"calendar_{int(year)}-{int(month):02d}.{extension}"


def _get_calendar_history_drive_folder(service) -> str:
    query = (
        "mimeType='application/vnd.google-apps.folder' and trashed=false and "
        "appProperties has { key='snsclub_calendar_history' and value='1' }"
    )
    files = service.files().list(q=query, spaces="drive", fields="files(id)", pageSize=1).execute().get("files", [])
    if files:
        return files[0]["id"]
    metadata = {
        "name": CALENDAR_HISTORY_DRIVE_FOLDER,
        "mimeType": "application/vnd.google-apps.folder",
        "appProperties": {"snsclub_calendar_history": "1"},
    }
    return service.files().create(body=metadata, fields="id").execute()["id"]


def _history_drive():
    """(service, folder_id) を返す。Driveが使えなければ (None, None)。"""
    service = _get_image_library_drive_service()
    if service is None or not _image_library_drive_scope_granted():
        return None, None
    try:
        return service, _get_calendar_history_drive_folder(service)
    except Exception:
        return None, None


def _find_history_file(service, folder_id: str, name: str):
    safe_name = name.replace("'", "")
    files = service.files().list(
        q=f"'{folder_id}' in parents and trashed=false and name='{safe_name}'",
        spaces="drive", fields="files(id,modifiedTime)", pageSize=1,
    ).execute().get("files", [])
    return files[0]["id"] if files else None


def _write_history_blob(year: int, month: int, extension: str, data: bytes, mimetype: str) -> bool:
    name = _calendar_history_name(year, month, extension)
    service, folder_id = _history_drive()
    if service is not None:
        try:
            media = MediaIoBaseUpload(io.BytesIO(data), mimetype=mimetype, resumable=False)
            file_id = _find_history_file(service, folder_id, name)
            if file_id:
                service.files().update(fileId=file_id, media_body=media).execute()
            else:
                service.files().create(
                    body={"name": name, "parents": [folder_id]}, media_body=media, fields="id"
                ).execute()
            return True
        except Exception:
            pass
    try:
        os.makedirs(CALENDAR_HISTORY_LOCAL_DIR, exist_ok=True)
        with open(os.path.join(CALENDAR_HISTORY_LOCAL_DIR, name), "wb") as f:
            f.write(data)
        return True
    except OSError:
        return False


def _read_history_blob(year: int, month: int, extension: str) -> bytes:
    name = _calendar_history_name(year, month, extension)
    service, folder_id = _history_drive()
    if service is not None:
        try:
            file_id = _find_history_file(service, folder_id, name)
            if not file_id:
                return b""
            output = io.BytesIO()
            downloader = MediaIoBaseDownload(output, service.files().get_media(fileId=file_id))
            done = False
            while not done:
                _, done = downloader.next_chunk()
            return output.getvalue()
        except Exception:
            return b""
    try:
        with open(os.path.join(CALENDAR_HISTORY_LOCAL_DIR, name), "rb") as f:
            return f.read()
    except OSError:
        return b""


def _delete_history_blobs(year: int, month: int) -> None:
    names = [_calendar_history_name(year, month, ext) for ext in ("json", "png")]
    service, folder_id = _history_drive()
    if service is not None:
        for name in names:
            try:
                file_id = _find_history_file(service, folder_id, name)
                if file_id:
                    service.files().delete(fileId=file_id).execute()
            except Exception:
                pass
    for name in names:
        try:
            os.remove(os.path.join(CALENDAR_HISTORY_LOCAL_DIR, name))
        except OSError:
            pass


def _save_calendar_history(year: int, month: int, state: dict) -> bool:
    payload = {
        "version": 1,
        "year": int(year),
        "month": int(month),
        "saved_at": datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y-%m-%d %H:%M"),
        "state": state,
    }
    data = json.dumps(payload, ensure_ascii=False, indent=1).encode("utf-8")
    return _write_history_blob(year, month, "json", data, "application/json")


def _load_calendar_history(year: int, month: int):
    data = _read_history_blob(year, month, "json")
    if not data:
        return None
    try:
        payload = json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    return payload if isinstance(payload, dict) and isinstance(payload.get("state"), dict) else None


def _calendar_state_fingerprint(state: dict) -> str:
    return hashlib.sha1(json.dumps(state, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def _touch_image_library_asset(path: str) -> None:
    try:
        if str(path or "").startswith(CALENDAR_IMAGE_LIBRARY_DRIVE_PREFIX):
            service = _get_image_library_drive_service()
            if service is None:
                return
            file_id = str(path)[len(CALENDAR_IMAGE_LIBRARY_DRIVE_PREFIX):]
            service.files().update(fileId=file_id, body={"modifiedTime": datetime.now(ZoneInfo("UTC")).isoformat()}).execute()
            _invalidate_image_library_cache()
            return
        if path and os.path.isfile(path):
            os.utime(path, None)
    except Exception:
        pass


def _delete_image_library_asset(path: str) -> None:
    if str(path or "").startswith(CALENDAR_IMAGE_LIBRARY_DRIVE_PREFIX):
        service = _get_image_library_drive_service()
        if service is None:
            raise OSError("Google Driveへ接続できません")
        file_id = str(path)[len(CALENDAR_IMAGE_LIBRARY_DRIVE_PREFIX):]
        service.files().delete(fileId=file_id).execute()
        st.session_state.setdefault("_drive_image_bytes_cache", {}).pop(file_id, None)
        _invalidate_image_library_cache()
        return
    os.remove(path)


def _render_image_library_picker(
    selected_path_key: str, widget_prefix: str, columns_count: int = 6, page_size: int = 24,
    on_selected=None, remembered_path=None,
) -> None:
    """共通画像ライブラリをサムネイルで表示し、選択結果を保存する。"""
    st.markdown("### 🖼️ 画像ライブラリ")
    if not _image_library_drive_scope_granted():
        st.warning(
            "Google Drive権限がありません。Google連携をやり直し、Driveへのアクセスを許可してください。"
        )
    else:
        st.caption(
            "Google Driveに保存中：同じGoogleアカウントなら別端末・翌月以降も利用できます。"
        )
    uploaded = st.file_uploader(
        "新しい画像をライブラリへ追加",
        type=["png", "jpg", "jpeg", "webp"],
        key=f"{widget_prefix}_upload",
        help=f"全予定で共通利用できます。最大{CALENDAR_IMAGE_LIBRARY_LIMIT}件です。",
    )
    if uploaded is not None:
        # アップロード欄に残ったファイルを再実行のたびに選択し直さないようにする。
        upload_id = str(getattr(uploaded, "file_id", "") or f"{uploaded.name}:{uploaded.size}")
        upload_processed_key = f"{widget_prefix}_upload_processed"
        if st.session_state.get(upload_processed_key) == upload_id:
            uploaded = None
        else:
            st.session_state[upload_processed_key] = upload_id
    if PASTE_IMAGE_AVAILABLE:
        pasted = paste_image(key=f"{widget_prefix}_paste", height=96)
        processed_key = f"{widget_prefix}_paste_processed"
        if pasted is not None and pasted.nonce and st.session_state.get(processed_key) != pasted.nonce:
            st.session_state[processed_key] = pasted.nonce
            uploaded = pasted  # 以降はファイルアップロードと同じ処理で保存する
    else:
        st.caption("貼り付け機能の部品（paste_image_componentフォルダ）が見つかりません。")
    if uploaded is not None:
        saved_path, save_error = _save_image_library_asset(uploaded)
        if save_error:
            st.error(save_error)
        elif saved_path:
            selection_changed = st.session_state.get(selected_path_key) != saved_path
            st.session_state[selected_path_key] = saved_path
            if on_selected:
                on_selected(saved_path)
            if selection_changed:
                st.rerun()

    assets = _list_image_library()
    st.caption(f"最近使用した順・{len(assets)}/{CALENDAR_IMAGE_LIBRARY_LIMIT}件")
    page_count = max(1, (len(assets) + page_size - 1) // page_size)
    page = st.number_input(
        "ページ", min_value=1, max_value=page_count, value=1, step=1,
        key=f"{widget_prefix}_page",
    )
    page_assets = assets[(int(page) - 1) * page_size:int(page) * page_size]
    current_path = st.session_state.get(selected_path_key)
    if not current_path and remembered_path:
        memory_col1, memory_col2 = st.columns([1, 5])
        with memory_col1:
            st.image(_read_saved_asset(remembered_path), width=64)
        with memory_col2:
            st.caption("🧠 この講師の記憶済みアイコンを自動で設定しています。違う場合は別の画像を選んでください。")

    columns = st.columns(columns_count)
    with columns[0]:
        st.markdown("#### 自動／なし")
        if st.button(
            "✓ 自動" if not current_path else "自動にする",
            key=f"{widget_prefix}_auto",
            use_container_width=True,
            help="記憶済みの講師アイコン → Instagram → カテゴリ別イラスト の順で自動設定します。",
        ):
            st.session_state[selected_path_key] = None
            st.rerun()
        if st.button(
            "✓ 画像なし" if current_path == EVENT_IMAGE_NONE else "画像なし",
            key=f"{widget_prefix}_none",
            use_container_width=True,
            help="この予定だけ、記憶済みアイコンやInstagram画像を使いません。",
        ):
            st.session_state[selected_path_key] = EVENT_IMAGE_NONE
            st.rerun()
    for index, (_, path) in enumerate(page_assets, start=1):
        with columns[index % columns_count]:
            st.image(_read_saved_asset(path), use_column_width=True)
            selected = current_path == path
            auto_selected = not current_path and remembered_path == path
            if st.button(
                "✓ 選択中" if selected else ("✓ 自動設定中" if auto_selected else "この画像を選択"),
                key=f"{widget_prefix}_asset_{hashlib.sha1(path.encode()).hexdigest()[:12]}",
                type="primary" if selected else "secondary",
                use_container_width=True,
            ):
                st.session_state[selected_path_key] = path
                _touch_image_library_asset(path)
                if on_selected:
                    on_selected(path)
                st.rerun()


@st.cache_data(show_spinner=False, max_entries=400)
def _library_thumbnail_data_uri(data: bytes) -> str:
    """ドラッグ用サムネイルを軽量化してコンポーネントへ渡す。"""
    if not data:
        return ""
    with Image.open(io.BytesIO(data)) as source:
        image = source.convert("RGBA")
        image.thumbnail((120, 120), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        image.save(output, format="WEBP", quality=76, method=4)
    return "data:image/webp;base64," + base64.b64encode(output.getvalue()).decode("ascii")


@st.cache_data(show_spinner=False, max_entries=24)
def _cached_calendar_preview(
    events, year, month, category_colors, event_images, renderer_version
) -> bytes:
    """描画コード更新時は古いプレビューキャッシュを使用しない。"""
    del renderer_version
    return generate_calendar_image(
        events,
        year,
        month,
        category_colors=category_colors,
        event_images=event_images,
    )


def _use_streamlit_oauth() -> bool:
    if not STREAMLIT_OAUTH_AVAILABLE:
        return False
    if not hasattr(st, "secrets"):
        return False
    return bool(st.secrets.get("GOOGLE_CLIENT_ID") and st.secrets.get("GOOGLE_CLIENT_SECRET"))


def _get_default_channel_name(event_type: str) -> str:
    """イベント種別からチャンネル名を返す"""
    if not event_type:
        return "交流会のお知らせ"
    if "万垢生限定オン会" in event_type or "万垢" in event_type:
        return "万垢お知らせチャンネル"
    if "ジャンル特化グルコン" in event_type:
        return "ジャンル特化グルコンのお知らせ"
    if "講師対談" in event_type or "生徒対談" in event_type or "オン会" in event_type:
        return "交流会のお知らせ"
    return "交流会のお知らせ"


def _split_channels(channels_text: str) -> list[str]:
    """カンマ・改行区切りの配信先をリスト化する"""
    if not channels_text:
        return []
    normalized = str(channels_text).replace("、", ",").replace("\n", ",")
    return [ch.strip() for ch in normalized.split(",") if ch.strip()]


def _join_channels(channels: list[str]) -> str:
    return ", ".join([ch for ch in channels if ch])


def _get_default_channel_names(event_type: str) -> list[str]:
    """CSVに配信先がない場合のデフォルト配信先"""
    if "万垢生限定オン会" in str(event_type) or "万垢" in str(event_type):
        return ["万垢お知らせチャンネル", "講師お知らせ", "専属講師チーム"]
    return [_get_default_channel_name(event_type)]


def _load_template_records() -> list[dict]:
    """テンプレートCSVからテンプレート本文・判定条件・配信タイミングを読み込む"""
    records = []
    if not os.path.exists(TEMPLATE_CSV_PATH):
        return records
    try:
        with open(TEMPLATE_CSV_PATH, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                event_type = (row.get("event_type") or "").strip()
                template = (row.get("template") or "").strip()
                if not event_type or not template:
                    continue
                channels = (row.get("channels") or "").strip()
                if not channels:
                    channels = _join_channels(_get_default_channel_names(event_type))
                records.append({
                    "event_type": event_type,
                    "template": template,
                    "channels": channels,
                    "match_keywords": (row.get("match_keywords") or "").strip(),
                    "delivery_time": (row.get("delivery_time") or "").strip(),
                    "delivery_day": (row.get("delivery_day") or "").strip(),
                })
    except Exception as e:
        st.error(f"テンプレートCSVの読み込みに失敗しました: {e}")
    return records


def _parse_template_csv(text: str) -> list[dict]:
    """Googleスプレッドシートから取得したCSVを検証する"""
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff")))
    fieldnames = [str(name or "").strip() for name in (reader.fieldnames or [])]
    required = set(TEMPLATE_CSV_FIELDS)
    missing = required - set(fieldnames)
    if missing:
        raise ValueError(
            "1行目に event_type, template, channels, match_keywords, delivery_time, delivery_day の6列が必要です。"
            f" 不足: {', '.join(sorted(missing))}"
        )

    records = []
    for row_number, row in enumerate(reader, start=2):
        event_type = (row.get("event_type") or "").strip()
        template = (row.get("template") or "").strip()
        channels = (row.get("channels") or "").strip()
        match_keywords = (row.get("match_keywords") or "").strip()
        delivery_time = (row.get("delivery_time") or "").strip()
        delivery_day = (row.get("delivery_day") or "").strip()
        if not event_type and not template and not channels and not match_keywords and not delivery_time and not delivery_day:
            continue
        if not event_type or not template:
            raise ValueError(f"{row_number}行目: event_type と template は必須です。")
        records.append({
            "event_type": event_type,
            "template": template,
            "channels": channels or _join_channels(_get_default_channel_names(event_type)),
            "match_keywords": match_keywords,
            "delivery_time": delivery_time,
            "delivery_day": delivery_day,
        })
    if not records:
        raise ValueError("有効なテンプレートが1件もありません。")
    return records


def _sheet_values_to_records(values: list[list], fields: list[str]) -> list[dict]:
    """スプレッドシートの行配列を辞書一覧に変換する"""
    if not values:
        return []
    headers = [str(v).strip() for v in values[0]]
    missing = set(fields) - set(headers)
    if missing:
        raise ValueError(f"必要な列がありません: {', '.join(sorted(missing))}")
    records = []
    for row_number, row in enumerate(values[1:], start=2):
        padded = list(row) + [""] * max(0, len(headers) - len(row))
        rec = {headers[i]: str(padded[i]).strip() for i in range(len(headers))}
        if any(rec.get(field, "") for field in fields):
            records.append(rec)
    return records


def _parse_template_sheet_values(values: list[list]) -> list[dict]:
    records = _sheet_values_to_records(values, TEMPLATE_CSV_FIELDS)
    normalized = []
    for row_number, rec in enumerate(records, start=2):
        event_type = rec.get("event_type", "").strip()
        template = rec.get("template", "").strip()
        channels = rec.get("channels", "").strip()
        if not event_type or not template:
            raise ValueError(f"テンプレート {row_number}行目: event_type と template は必須です。")
        normalized.append({
            "event_type": event_type,
            "template": template,
            "channels": channels or _join_channels(_get_default_channel_names(event_type)),
            "match_keywords": rec.get("match_keywords", "").strip(),
            "delivery_time": rec.get("delivery_time", "").strip(),
            "delivery_day": rec.get("delivery_day", "").strip(),
        })
    if not normalized:
        raise ValueError("有効なテンプレートが1件もありません。")
    return normalized


def _fetch_template_records_from_sheet() -> list[dict]:
    """GoogleスプレッドシートをCSVとして手動取得する"""
    query = urllib.parse.urlencode({
        "format": "csv",
        "gid": TEMPLATE_SHEET_GID,
        "_": int(datetime.now().timestamp()),
    })
    export_url = f"https://docs.google.com/spreadsheets/d/{TEMPLATE_SHEET_ID}/export?{query}"
    request = urllib.request.Request(export_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        text = response.read().decode("utf-8-sig")
    return _parse_template_csv(text)


def _save_template_records(records: list[dict]) -> tuple[bool, str]:
    """テンプレート一覧をCSVへ保存する"""
    try:
        os.makedirs(os.path.dirname(TEMPLATE_CSV_PATH), exist_ok=True)
        tmp_path = TEMPLATE_CSV_PATH + ".tmp"
        with open(tmp_path, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=TEMPLATE_CSV_FIELDS)
            writer.writeheader()
            for rec in records:
                event_type = (rec.get("event_type") or "").strip()
                template = (rec.get("template") or "").strip()
                channels = (rec.get("channels") or "").strip()
                if event_type and template:
                    writer.writerow({
                        "event_type": event_type,
                        "template": template,
                        "channels": channels or _join_channels(_get_default_channel_names(event_type)),
                        "match_keywords": (rec.get("match_keywords") or "").strip(),
                        "delivery_time": (rec.get("delivery_time") or "").strip(),
                        "delivery_day": (rec.get("delivery_day") or "").strip(),
                    })
        os.replace(tmp_path, TEMPLATE_CSV_PATH)
        return True, "保存しました"
    except Exception as e:
        return False, str(e)


def _sync_templates_from_google_sheet(creds) -> int:
    """Googleスプレッドシートの最新版を取得してローカルキャッシュへ反映する。"""
    template_values = fetch_spreadsheet_values(creds, TEMPLATE_SHEET_ID, TEMPLATE_SHEET_RANGE)
    sheet_records = _parse_template_sheet_values(template_values)
    ok, msg = _save_template_records(sheet_records)
    if not ok:
        raise RuntimeError(msg)
    synced_at = datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y/%m/%d %H:%M")
    _backup_templates_to_drive(synced_at)
    st.session_state["template_source"] = {"kind": "sheet", "at": synced_at}
    return len(sheet_records)


# ---- テンプレートの控え（最後にスプレッドシートから取得できた版をGoogleドライブに保存） ----
# Streamlit Cloud ではサーバー上の保存ファイルが再起動のたびに消え、GitHub上の
# templates/templates.csv（古い版）に戻ってしまう。取得に失敗したときはドライブの控えを使う。
TEMPLATE_BACKUP_DRIVE_FOLDER = "SnsClub テンプレート控え"
TEMPLATE_BACKUP_FILE_NAME = "templates_backup.csv"


def _template_backup_drive():
    service = _get_image_library_drive_service()
    if service is None or not _image_library_drive_scope_granted():
        return None, None
    query = (
        "mimeType='application/vnd.google-apps.folder' and trashed=false and "
        "appProperties has { key='snsclub_template_backup' and value='1' }"
    )
    files = service.files().list(q=query, spaces="drive", fields="files(id)", pageSize=1).execute().get("files", [])
    if files:
        return service, files[0]["id"]
    folder = service.files().create(
        body={
            "name": TEMPLATE_BACKUP_DRIVE_FOLDER,
            "mimeType": "application/vnd.google-apps.folder",
            "appProperties": {"snsclub_template_backup": "1"},
        },
        fields="id",
    ).execute()
    return service, folder["id"]


def _backup_templates_to_drive(synced_at: str) -> bool:
    """今のテンプレートCSVをドライブへ控えとして保存する（失敗しても同期自体は成功扱い）。"""
    try:
        with open(TEMPLATE_CSV_PATH, "rb") as f:
            data = f.read()
        service, folder_id = _template_backup_drive()
        if service is None:
            return False
        media = MediaIoBaseUpload(io.BytesIO(data), mimetype="text/csv", resumable=False)
        body = {"appProperties": {"synced_at": synced_at}}
        file_id = _find_history_file(service, folder_id, TEMPLATE_BACKUP_FILE_NAME)
        if file_id:
            service.files().update(fileId=file_id, body=body, media_body=media).execute()
        else:
            service.files().create(
                body={**body, "name": TEMPLATE_BACKUP_FILE_NAME, "parents": [folder_id]},
                media_body=media, fields="id",
            ).execute()
        return True
    except Exception:
        return False


def _restore_templates_from_drive_backup() -> str:
    """ドライブの控えをテンプレートとして読み込む。成功したら控えの保存日時を返す。"""
    service, folder_id = _template_backup_drive()
    if service is None:
        return ""
    files = service.files().list(
        q=f"'{folder_id}' in parents and trashed=false and name='{TEMPLATE_BACKUP_FILE_NAME}'",
        spaces="drive", fields="files(id,appProperties,modifiedTime)", pageSize=1,
    ).execute().get("files", [])
    if not files:
        return ""
    output = io.BytesIO()
    downloader = MediaIoBaseDownload(output, service.files().get_media(fileId=files[0]["id"]))
    done = False
    while not done:
        _, done = downloader.next_chunk()
    records = _parse_template_csv(output.getvalue().decode("utf-8-sig"))
    ok, msg = _save_template_records(records)
    if not ok:
        raise RuntimeError(msg)
    synced_at = (files[0].get("appProperties") or {}).get("synced_at") or files[0].get("modifiedTime", "")[:16]
    st.session_state["template_source"] = {"kind": "drive_backup", "at": synced_at}
    return synced_at or "日時不明"


def _keyword_groups(text: str) -> list[list[str]]:
    """判定キーワードを解析する。カンマ区切りはAND、|区切りはOR。"""
    groups = []
    for raw_group in str(text or "").split("|"):
        keywords = [k.strip() for k in re.split(r"[,、+\n]+", raw_group) if k.strip()]
        if keywords:
            groups.append(keywords)
    return groups


def _apply_template_keyword_match(event_data: dict) -> dict:
    """イベント名と判定キーワードを照合し、最も具体的なテンプレート種別を適用する。"""
    result = event_data.copy()
    event_name = (
        str(result.get("_raw_summary", "") or "").strip()
        or str(result.get("event_name", "") or "").strip()
    )
    if not event_name:
        return result

    # テンプレートCSVの同期前・キャッシュ更新前でも、講師名を持たない
    # 初心者ツール相談会を確実に事前告知テンプレートへ割り当てる。
    if "初心者ツール相談会" in event_name:
        result["event_type"] = "初心者ツール相談会（事前告知）"
        return result

    best = None
    for row_index, rec in enumerate(_load_template_records()):
        for keywords in _keyword_groups(rec.get("match_keywords", "")):
            if all(keyword in event_name for keyword in keywords):
                # キーワード数が多く、文字数が長い（より具体的な）ルールを優先する。
                score = (len(keywords), sum(len(keyword) for keyword in keywords), -row_index)
                if best is None or score > best[0]:
                    best = (score, rec.get("event_type", ""))
    if best and best[1]:
        result["event_type"] = best[1]
    return result


def _validate_announcement_event(generator: AnnouncementGenerator, event_data: dict) -> tuple[bool, list[str]]:
    """告知文生成用の検証。

    講師名・ジャンル・Instagramは、その種別のテンプレート本文で {{変数}} として
    使われているときだけ必須にする（オン会・万垢オン会・初心者ツール相談会などは講師なし）。
    """
    is_valid, errors = generator.validate_event_data(event_data)
    event_type = str(event_data.get("event_type", "") or "")
    templates_text = "\n".join(
        str(rec.get("template", "") or "") for rec in _find_template_records(event_type)
    )
    if "初心者ツール相談会" in event_type and not templates_text:
        templates_text = " "  # テンプレート未同期でも講師名は不要
    if templates_text:
        optional_fields = [
            field for field in ("teacher_name", "genre", "instagram_url")
            if "{{" + field + "}}" not in templates_text
        ]
        errors = [
            error for error in errors
            if not any(f"'{field}'" in error for field in optional_fields)
        ]
        is_valid = not errors
    return is_valid, errors


def _find_template_records(event_type: str) -> list[dict]:
    """同じイベント種別のテンプレート行をすべて返す"""
    target = str(event_type or "").strip()
    return [rec for rec in _load_template_records() if rec.get("event_type") == target]


def _get_channel_names(event_type: str) -> list[str]:
    """イベント種別に応じた配信先一覧を返す"""
    records = _find_template_records(event_type)
    channels = []
    for rec in records:
        for ch in _split_channels(rec.get("channels", "")):
            if ch not in channels:
                channels.append(ch)
    return channels or _get_default_channel_names(event_type)


def _generate_announcement_items(generator: AnnouncementGenerator, event_data: dict) -> list[dict]:
    """テンプレート行ごとに告知文と配信先を生成する"""
    event_type = (event_data.get("event_type") or "").strip()
    records = _find_template_records(event_type)
    items = []
    if records:
        for rec in records:
            msg = generator.generate_from_template(rec.get("template", ""), event_data)
            if not msg:
                continue
            channels = _split_channels(rec.get("channels", "")) or _get_default_channel_names(event_type)
            for channel in channels:
                items.append({
                    "message": msg,
                    "channel": channel,
                    "delivery_time": (rec.get("delivery_time") or "").strip(),
                    "delivery_day": (rec.get("delivery_day") or "").strip(),
                })
    else:
        msg = generator.generate(event_data)
        if msg:
            for channel in _get_default_channel_names(event_type):
                items.append({"message": msg, "channel": channel, "delivery_time": "", "delivery_day": ""})
    return items


def _infer_event_year(month: int, event_year=None) -> int:
    """開催年が分からない場合は、今日に一番近くなる年を選ぶ（12月に1月分を作る場合は翌年）。"""
    from datetime import datetime
    try:
        if event_year:
            return int(event_year)
    except (TypeError, ValueError):
        pass
    today = datetime.now(ZoneInfo("Asia/Tokyo"))
    month_index = today.year * 12 + today.month
    candidates = (today.year - 1, today.year, today.year + 1)
    return min(candidates, key=lambda y: abs(y * 12 + int(month) - month_index))


def _format_post_date(dt) -> str:
    """配信日の表示形式：2027/1/4"""
    return f"{dt.year}/{dt.month}/{dt.day}"


def _get_post_date_time(
    event_type: str,
    event_date: str,
    event_time: str,
    delivery_time: str = "",
    delivery_day: str = "",
    event_year=None,
):
    """
    delivery_day（当日／前日）と delivery_time があればスプレッドシート設定を優先する。
    対応形式: HH:MM / 当日HH:MM / 前日HH:MM / 15分前 / 開始15分前。
    空欄の場合は従来どおりイベント種別から判定する。
    戻り値: (日付文字列 "YYYY/M/D", 時間文字列 "HH:MM")
    """
    from datetime import datetime, timedelta
    post_date_str, post_time_str = str(event_date), str(event_time)
    try:
        parts = str(event_date).strip().split("/")
        if len(parts) >= 3:  # 2027/1/4 形式
            event_year, m, d = int(parts[0]), int(parts[1]), int(re.match(r"\d+", parts[2]).group())
        elif len(parts) >= 2:
            m, d = int(parts[0]), int(re.match(r"\d+", parts[1]).group())
        else:
            return (event_date, "18:00" if "事前告知" in str(event_type) else event_time)
        year = _infer_event_year(m, event_year)
        event_dt = datetime(year, m, d)
        setting = re.sub(r"\s+", "", str(delivery_time or "").strip())
        selected_day = re.sub(r"\s+", "", str(delivery_day or "").strip())
        relative_match = re.fullmatch(r"(?:開始)?(\d+)分前", setting)
        fixed_match = re.fullmatch(r"(?:(前日|当日))?(\d{1,2}):(\d{2})", setting)
        if relative_match:
            t = str(event_time).strip()
            if ":" in t:
                h, mi = [int(v) for v in t.split(":", 1)]
                post_dt = datetime(year, m, d, h, mi) - timedelta(minutes=int(relative_match.group(1)))
                return (_format_post_date(post_dt), f"{post_dt.hour:02d}:{post_dt.minute:02d}")
        elif fixed_match:
            day_label, hour, minute = fixed_match.groups()
            day_label = day_label or selected_day
            post_dt = event_dt - timedelta(days=1 if day_label == "前日" else 0)
            return (_format_post_date(post_dt), f"{int(hour):02d}:{int(minute):02d}")
        elif selected_day in ("前日", "当日"):
            post_dt = event_dt - timedelta(days=1 if selected_day == "前日" else 0)
            default_time = "18:00" if selected_day == "前日" else "08:00"
            return (_format_post_date(post_dt), default_time)

        if "当日告知" in str(event_type):
            post_date_str = _format_post_date(event_dt)
            post_time_str = "08:00"
        elif "事前告知" in str(event_type):
            prev = event_dt - timedelta(days=1)
            post_date_str = _format_post_date(prev)
            post_time_str = "18:00"
        elif "間もなく開始" in str(event_type) or "まもなく" in str(event_type):
            post_date_str = _format_post_date(event_dt)
            t = str(event_time).strip()
            if ":" in t:
                parts_t = t.split(":")
                h = int(parts_t[0])
                mi = int(parts_t[1]) if len(parts_t) > 1 else 0
                t_dt = datetime(year, m, d, h, mi) - timedelta(minutes=15)
                post_date_str = _format_post_date(t_dt)
                post_time_str = f"{t_dt.hour:02d}:{t_dt.minute:02d}"
            else:
                post_time_str = t
        else:
            post_date_str = _format_post_date(event_dt)
            post_time_str = "18:00" if "事前告知" in str(event_type) else str(event_time)
    except Exception:
        post_date_str = event_date
        post_time_str = "08:00" if "当日告知" in str(event_type) else ("18:00" if "事前告知" in str(event_type) else event_time)
    return (post_date_str, post_time_str)


def _handle_oauth_callback():
    q = st.query_params
    code = q.get("code")
    state = q.get("state")
    if code and isinstance(code, list):
        code = code[0]
    if state and isinstance(state, list):
        state = state[0]
    if not code:
        return
    # 既に連携済みでURLにcodeだけ残っている場合：交換せずそのまま表示（rerunしない＝セッション維持）
    if "google_credentials" in st.session_state:
        return
    redirect_uri = os.environ.get("REDIRECT_URI") or (
        st.secrets.get("REDIRECT_URI") if hasattr(st, "secrets") else None
    ) or "http://localhost:8501"
    pkce_map = st.session_state.get("oauth_pkce_map", {})
    code_verifier = pkce_map.get(state) if state else st.session_state.get("oauth_code_verifier")
    try:
        creds = exchange_code_for_credentials(
            redirect_uri,
            code,
            state=state,
            code_verifier=code_verifier,
        )
    except Exception as e:
        st.session_state["oauth_error"] = str(e)
        return
    if creds:
        st.session_state["google_credentials"] = credentials_to_dict(creds)
        st.session_state["oauth_just_completed"] = True
        if "oauth_code_verifier" in st.session_state:
            del st.session_state["oauth_code_verifier"]
        if state and isinstance(pkce_map, dict) and state in pkce_map:
            del pkce_map[state]
            st.session_state["oauth_pkce_map"] = pkce_map
        if "oauth_error" in st.session_state:
            del st.session_state["oauth_error"]
        # rerunしない＝このまま描画を続けて「連携済み」を表示（Streamlit Cloudでrerunするとセッションが消えて空白になるため）
    else:
        st.session_state["oauth_error"] = "トークンの取得に失敗しました。もう一度「Googleカレンダーと連携する」からやり直してください。"

if GOOGLE_API_AVAILABLE and not _use_streamlit_oauth():
    _handle_oauth_callback()

# ページを開き直した際は、そのセッションでGoogle連携が確認でき次第、
# スプレッドシートの最新版を1回だけ自動取得する。
if GOOGLE_API_AVAILABLE and st.session_state.get("google_credentials"):
    if not st.session_state.get("template_sheet_auto_loaded"):
        try:
            auto_creds = dict_to_credentials(st.session_state["google_credentials"])
            auto_creds, updated = refresh_credentials_if_needed(auto_creds)
            if updated is not None:
                st.session_state["google_credentials"] = updated
            auto_count = _sync_templates_from_google_sheet(auto_creds)
            updated_at = datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y/%m/%d %H:%M:%S")
            st.session_state["template_sheet_synced_at"] = updated_at
            st.session_state["template_sheet_sync_message"] = (
                f"リロード時にスプレッドシート最新版を{auto_count}件反映しました。"
            )
            st.session_state["template_sheet_auto_loaded"] = True
            st.session_state.pop("template_sheet_auto_error", None)
        except Exception as e:
            # カレンダー等の利用は止めず、テンプレート管理タブで再試行できるようにする。
            st.session_state["template_sheet_auto_error"] = str(e)
            # 古い同梱テンプレートに戻らないよう、ドライブの控え（最後に取得できた版）を使う。
            if not st.session_state.get("template_backup_restore_tried"):
                st.session_state["template_backup_restore_tried"] = True
                try:
                    _restore_templates_from_drive_backup()
                except Exception:
                    pass

# スプレッドシートの最新版を使えていないときは、どの画面でも目立つように知らせる。
_template_source = st.session_state.get("template_source") or {}
if _template_source.get("kind") != "sheet":
    if _template_source.get("kind") == "drive_backup":
        st.warning(
            "⚠️ **スプレッドシートの最新テンプレートを読み込めていません。**"
            f"Googleドライブに保存してある控え（{_template_source.get('at')} 時点）を使っています。"
            "スプレッドシートを最近変更した場合は、テンプレート管理タブの"
            "「スプレッドシートの変更をツールへ反映」を押してから告知文を作成してください。"
        )
    elif st.session_state.get("google_credentials"):
        st.error(
            "🚨 **スプレッドシートのテンプレートを読み込めていません。古いテンプレートで告知文が作られます。**"
            "テンプレート管理タブの「スプレッドシートの変更をツールへ反映」を押してください。"
            + (f"（詳細：{st.session_state.get('template_sheet_auto_error')}）"
               if st.session_state.get("template_sheet_auto_error") else "")
        )
    else:
        st.info(
            "ℹ️ Googleと連携すると、スプレッドシートの最新テンプレートが自動で読み込まれます。"
            "連携前はツールに同梱のテンプレートが使われます。"
        )

tab_names = ["🔗 Googleカレンダーと連携", "🖼️ カレンダー画像", "✏️ 手動入力", "📝 テンプレート管理"]
if not GOOGLE_API_AVAILABLE:
    tab_names = ["✏️ 手動入力", "📝 テンプレート管理"]

tabs = st.tabs(tab_names)
tab_idx = 0

if GOOGLE_API_AVAILABLE:
    with tabs[tab_idx]:
        redirect_uri = os.environ.get("REDIRECT_URI") or (
            st.secrets.get("REDIRECT_URI") if hasattr(st, "secrets") else None
        ) or "http://localhost:8501"
        auth_payload = get_authorization_url(redirect_uri)
        auth_url = auth_payload[0] if auth_payload else None
        client_id = st.secrets.get("GOOGLE_CLIENT_ID") if hasattr(st, "secrets") else None
        client_secret = st.secrets.get("GOOGLE_CLIENT_SECRET") if hasattr(st, "secrets") else None

        if "oauth_error" in st.session_state:
            st.error(st.session_state["oauth_error"])
            if st.button("エラーを消す"):
                del st.session_state["oauth_error"]
                st.rerun()
        if "google_credentials" not in st.session_state:
            st.markdown("**Googleカレンダーと連携して、予定を自動で取り込みます**")
            oauth_linked = False
            if _use_streamlit_oauth() and client_id and client_secret:
                try:
                    oauth2 = OAuth2Component(
                        client_id=client_id,
                        client_secret=client_secret,
                        authorize_endpoint=GOOGLE_AUTH_URL,
                        token_endpoint=GOOGLE_TOKEN_URL,
                    )
                    oauth_result = oauth2.authorize_button(
                        name="🔗 Googleカレンダーと連携する",
                        redirect_uri=redirect_uri,
                        scope=GOOGLE_SCOPE_STR,
                        pkce="S256",
                        key="oauth_google_connect",
                    )
                    if oauth_result and isinstance(oauth_result, dict):
                        token_data = oauth_result.get("token", oauth_result)
                        access_token = token_data.get("access_token") or token_data.get("token")
                        if access_token:
                            creds = Credentials(
                                token=access_token,
                                refresh_token=token_data.get("refresh_token"),
                                token_uri=GOOGLE_TOKEN_URL,
                                client_id=client_id,
                                client_secret=client_secret,
                                scopes=GOOGLE_SCOPE_LIST,
                            )
                            st.session_state["google_credentials"] = credentials_to_dict(creds)
                            st.session_state["oauth_just_completed"] = True
                            if "oauth_error" in st.session_state:
                                del st.session_state["oauth_error"]
                            oauth_linked = True
                            st.rerun()
                except Exception as e:
                    err_text = str(e)
                    if "DOES NOT MATCH OR OUT OF DATE" in err_text:
                        # 古いstate付きURLで戻った場合はクエリを捨てて再試行可能にする
                        try:
                            st.query_params.clear()
                        except Exception:
                            pass
                        st.session_state["oauth_error"] = (
                            "認証セッションが期限切れになりました。"
                            " もう一度「Googleカレンダーと連携する」を押してください。"
                        )
                    else:
                        st.session_state["oauth_error"] = f"streamlit-oauth連携エラー: {err_text}"

            # フォールバック（従来フロー）は streamlit-oauth 未使用時のみ表示
            if (not _use_streamlit_oauth()) and (not oauth_linked):
                if auth_url:
                    st.markdown(
                        f'<a href="{auth_url}" style="display:inline-block;padding:0.5rem 1rem;'
                        'background:#FF4B4B;color:white;text-decoration:none;border-radius:0.5rem;font-weight:500;">'
                        '🔗 Googleカレンダーと連携する</a>',
                        unsafe_allow_html=True,
                    )
                    st.caption("クリックしてGoogleでログインし、許可するとこのページに戻り「連携済み」と表示されます。")
                else:
                    st.info("Google連携を使うには、管理者がGoogle CloudでOAuth設定を行う必要があります。")
        else:
            creds_dict = st.session_state["google_credentials"]
            creds = dict_to_credentials(creds_dict)
            if creds is None:
                del st.session_state["google_credentials"]
                st.rerun()

            if st.session_state.get("oauth_just_completed"):
                st.success("✅ 連携が完了しました！「予定を取得」でカレンダーから予定を取り込めます。")
                st.session_state["oauth_just_completed"] = False
            else:
                st.success("Googleカレンダーと連携済みです")
            if st.button("🔓 連携を解除"):
                del st.session_state["google_credentials"]
                st.session_state.pop("template_sheet_auto_loaded", None)
                st.session_state.pop("template_sheet_auto_error", None)
                if "calendar_events" in st.session_state:
                    del st.session_state["calendar_events"]
                if "calendar_image_events" in st.session_state:
                    del st.session_state["calendar_image_events"]
                if "calendar_list" in st.session_state:
                    del st.session_state["calendar_list"]
                st.rerun()

            # カレンダー一覧を取得（初回のみ）
            if "calendar_list" not in st.session_state:
                with st.spinner("カレンダー一覧を取得しています..."):
                    try:
                        creds, updated = refresh_credentials_if_needed(creds)
                        if updated is not None:
                            st.session_state["google_credentials"] = updated
                        cal_list = fetch_calendar_list(creds)
                        st.session_state["calendar_list"] = cal_list if cal_list else [{"id": "primary", "summary": "メイン"}]
                    except Exception as e:
                        st.warning(f"カレンダー一覧の取得でエラーが発生したため、メインカレンダーのみ表示します: {e}")
                        st.session_state["calendar_list"] = [{"id": "primary", "summary": "メイン"}]

            cal_list = st.session_state.get("calendar_list", [{"id": "primary", "summary": "メイン"}])
            cal_options = [f"{c.get('summary', '')} ({c.get('id', '')})" for c in cal_list]
            cal_ids = [c.get("id", "primary") for c in cal_list]
            cal_idx = st.selectbox("取得するカレンダーを選択", range(len(cal_list)), format_func=lambda i: cal_options[i])
            selected_calendar_id = cal_ids[cal_idx] if cal_ids else "primary"

            fetch_start = st.date_input(
                "取得開始日（この日から1ヶ月分を取得）",
                value=date.today(),
                key="calendar_fetch_start",
            )
            st.caption("例: 3月1日から取りたい場合は 3/1 を選択してください。")

            if st.button("📅 予定を取得（1ヶ月分）"):
                with st.spinner(f"{fetch_start} から1ヶ月分の予定を取得しています..."):
                    try:
                        creds, updated = refresh_credentials_if_needed(creds)
                        if updated is not None:
                            st.session_state["google_credentials"] = updated
                        events = fetch_upcoming_events(
                            creds,
                            calendar_id=selected_calendar_id,
                            max_results=250,
                            days_ahead=31,
                            start_date=fetch_start,
                        )
                        event_data_list = []
                        calendar_image_event_list = []
                        for ev in events:
                            summary = (ev.get("summary") or "").strip()
                            if not summary:
                                continue
                            ed = api_event_to_event_data(ev, parse_event_name)
                            ed["_id"] = ev.get("id", "")
                            ed = _apply_template_keyword_match(ed)
                            # カレンダー画像には週報提出を含む全予定を保持する。
                            calendar_image_event_list.append(ed)
                            # 告知文・月全体案内では従来どおり除外設定を適用する。
                            if any(exc in summary for exc in CALENDAR_EXCLUDE_TITLES):
                                continue
                            event_data_list.append(ed)
                        st.session_state["calendar_events"] = event_data_list
                        st.session_state["calendar_image_events"] = calendar_image_event_list
                    except Exception as e:
                        st.error(f"予定の取得に失敗しました: {e}")

            if "calendar_events" in st.session_state and st.session_state["calendar_events"]:
                events_list = st.session_state["calendar_events"]
                options = [
                    f"{ed.get('date', '')} {ed.get('time', '')}｜{ed.get('_raw_summary', '')[:40]}"
                    for ed in events_list
                ]
                selected = st.selectbox("告知文を生成する予定を選んでください", range(len(options)), format_func=lambda i: options[i])
                if st.button("📝 この予定で告知文を生成", type="primary"):
                    ed = _apply_template_keyword_match(events_list[selected])
                    for k in ("_id", "_raw_summary", "_raw_description"):
                        ed.pop(k, None)
                    try:
                        generator = AnnouncementGenerator()
                        is_valid, errors = _validate_announcement_event(generator, ed)
                        if not is_valid:
                            st.warning("入力情報に不備があります（手動入力タブで補完してください）")
                            for err in errors:
                                st.write(f"• {err}")
                        else:
                            items = _generate_announcement_items(generator, ed)
                            if items:
                                st.success("告知文を生成しました！")
                                for item_idx, item in enumerate(items):
                                    st.text_area(
                                        f"生成された告知文｜配信先：{item['channel']}",
                                        item["message"],
                                        height=400,
                                        key=f"announcement_output_linked_{item_idx}",
                                    )
                                st.caption("💡 上のテキストを選択して Ctrl+C（Mac: Cmd+C）でコピーできます")
                            else:
                                st.error("告知文の生成に失敗しました")
                    except Exception as e:
                        st.error(f"エラー: {e}")

                st.divider()
                st.markdown("**1ヶ月分を一括生成してスプレッドシート用に出力**")
                if st.button("📋 1ヶ月分の告知文を一括生成", type="primary", key="btn_bulk"):
                    generator = AnnouncementGenerator()
                    rows = []
                    unmatched_events = []
                    for original_ed in events_list:
                        original_title = " ".join(
                            str(original_ed.get(key, "") or "")
                            for key in ("_raw_summary", "event_name", "event_type")
                        )
                        if "成果報告" in original_title:
                            continue
                        ed = _apply_template_keyword_match(original_ed)
                        event_type_original = str(ed.get("event_type", "") or "").strip()
                        if event_type_original not in generator.templates:
                            event_name = (
                                str(ed.get("_raw_summary", "") or "").strip()
                                or str(ed.get("event_name", "") or "").strip()
                                or "イベント名未設定"
                            )
                            unmatched_events.append({
                                "開催日": ed.get("date", ""),
                                "開始時間": ed.get("time", ""),
                                "イベント名": event_name,
                            })
                        ev_copy = ed.copy()
                        for k in ("_id", "_raw_summary", "_raw_description"):
                            ev_copy.pop(k, None)
                        event_type = ev_copy.get("event_type", "")
                        # 1件の予定につき「事前告知」と「まもなく開始」の2行を出力（全日程に適用）
                        for is_soon in (False, True):
                            if is_soon:
                                if "（事前告知）" not in event_type:
                                    continue
                                ev_row = ev_copy.copy()
                                ev_row["event_type"] = event_type.replace("（事前告知）", "（間もなく開始）")
                            else:
                                ev_row = ev_copy
                            row_type = ev_row.get("event_type", "")
                            is_valid = _validate_announcement_event(generator, ev_row)[0]
                            if not is_valid:
                                continue
                            items = _generate_announcement_items(generator, ev_row)
                            for item in items:
                                post_date, post_time = _get_post_date_time(
                                    row_type,
                                    ev_row.get("date", ""),
                                    ev_row.get("time", ""),
                                    item.get("delivery_time", ""),
                                    item.get("delivery_day", ""),
                                    ev_row.get("_year"),
                                )
                                rows.append({
                                    "メッセージ": item["message"].replace("\r", "\n"),
                                    "日付": post_date,
                                    "時間": post_time,
                                    "チャンネル名": item["channel"],
                                })
                    if unmatched_events:
                        st.warning(
                            f"⚠️ テンプレート未登録のイベントが{len(unmatched_events)}件あります。"
                            "新しいイベントの可能性があるため、内容を確認してください。"
                        )
                        st.dataframe(
                            unmatched_events,
                            use_container_width=True,
                            hide_index=True,
                            column_config={
                                "開催日": st.column_config.TextColumn("開催日", width="small"),
                                "開始時間": st.column_config.TextColumn("開始時間", width="small"),
                                "イベント名": st.column_config.TextColumn("イベント名", width="large"),
                            },
                        )
                        st.caption(
                            "💡 告知が必要なイベントは、Googleスプレッドシートの「テンプレート」タブへ追加し、"
                            "「スプレッドシートの変更をツールへ反映」を押してください。"
                        )
                    else:
                        st.success("✅ 取得したイベントはすべてテンプレートに登録されています。")
                    if rows:
                        import io
                        import csv as csv_module
                        st.success(f"{len(rows)}件の告知文を生成しました。")
                        st.dataframe(rows, use_container_width=True, height=400, column_config={"メッセージ": st.column_config.TextColumn("メッセージ", width="large")})
                        buf = io.StringIO()
                        w = csv_module.writer(buf)
                        w.writerow(["メッセージ", "日付", "時間", "チャンネル名"])
                        for r in rows:
                            w.writerow([r["メッセージ"], r["日付"], r["時間"], r["チャンネル名"]])
                        csv_str = buf.getvalue()
                        st.download_button(
                            "📥 CSVをダウンロード（A=メッセージ, B=日付, C=時間, D=チャンネル名）",
                            csv_str.encode("utf-8-sig"),
                            file_name="告知文一覧.csv",
                            mime="text/csv; charset=utf-8",
                            key="dl_bulk_csv",
                        )
                        st.caption("💡 当日告知＝開催当日08:00。事前告知＝前日18:00。まもなく開始＝開始15分前。A列=メッセージ, B列=日付(投稿日), C列=時間(投稿時間), D列=チャンネル名。")
                    else:
                        st.warning("生成できる予定がありませんでした。")

                st.divider()
                st.markdown("**月全体の案内文を生成**")
                if st.button("📅 月全体の案内文を生成", type="primary", key="btn_monthly"):
                    ev_clean = [
                        _apply_template_keyword_match(ed)
                        for ed in events_list
                        if "成果報告" not in " ".join(
                            str(ed.get(key, "") or "")
                            for key in ("_raw_summary", "event_name", "event_type")
                        )
                    ]
                    for ed in ev_clean:
                        for k in ("_id", "_raw_summary", "_raw_description"):
                            ed.pop(k, None)
                    try:
                        from datetime import datetime as dt
                        if ev_clean and ev_clean[0].get("date"):
                            parts = str(ev_clean[0]["date"]).strip().split("/")
                            month_str = f"{int(parts[0])}月" if parts else f"{dt.now().month}月"
                        else:
                            month_str = f"{dt.now().month}月"
                        overview = build_monthly_overview(ev_clean, month_str)
                        st.success("月全体の案内文を生成しました！")
                        st.text_area(
                            "月全体の案内文（コピーしてDiscordに貼り付けてください）",
                            overview,
                            height=500,
                            key="monthly_overview_output",
                        )
                        st.caption("💡 その他ジャンル→オン会→特別講義→講師対談→生徒対談→ジャンル特化グルコン（ジャンルごと・日付順）")
                    except Exception as e:
                        st.error(f"エラー: {e}")
    tab_idx += 1

    with tabs[tab_idx]:
        st.markdown("**🖼️ 1ヶ月分の予定からカレンダー画像を作成**")
        st.caption(
            "先に「Googleカレンダーと連携」タブで予定を取得してください。"
            "背景色とイラストは生成するたびに変更できます。"
        )

        calendar_events = st.session_state.get(
            "calendar_image_events", st.session_state.get("calendar_events", [])
        )
        if not calendar_events:
            st.info("予定がまだありません。Googleカレンダータブで「📅 予定を取得」を押してください。")
        else:
            first_date = str(calendar_events[0].get("date", "") or "")
            try:
                default_month = int(first_date.split("/")[0])
            except (ValueError, IndexError):
                default_month = datetime.now().month
            year_col, month_col = st.columns(2)
            with year_col:
                image_year = st.number_input("年", min_value=2020, max_value=2100, value=datetime.now().year, step=1)
            with month_col:
                image_month = st.number_input("月", min_value=1, max_value=12, value=default_month, step=1)

            month_events = []
            for event in calendar_events:
                try:
                    if int(str(event.get("date", "")).split("/")[0]) == int(image_month):
                        month_events.append(event)
                except (ValueError, IndexError):
                    continue

            st.write(f"**対象予定：{len(month_events)}件**")
            render_month_events = []
            event_images = {}
            event_image_paths = []
            if month_events:
                def calendar_event_key(event, event_index):
                    raw_key = str(event.get("_id") or (
                        f"{event.get('date', '')}|{event.get('time', '')}|"
                        f"{event.get('_raw_summary', '') or event.get('event_name', '')}|{event_index}"
                    ))
                    return hashlib.sha1(raw_key.encode("utf-8")).hexdigest()[:16]

                def default_height_weight(selected_index):
                    selected = month_events[selected_index]
                    return (
                        1.0
                        if classify_event(selected) in ("成果報告", "週報提出")
                        else 6.0
                    )

                def default_calendar_setting(event, setting_name):
                    is_submission = classify_event(event) in ("成果報告", "週報提出")
                    event_title = " ".join(
                        str(event.get(key, "") or "")
                        for key in ("_raw_summary", "event_name", "event_type")
                    )
                    is_beginner_tool = "初心者ツール" in event_title and "相談会" in event_title
                    if setting_name == "_calendar_font_size":
                        return 16 if is_submission else 17
                    if setting_name == "_calendar_max_lines":
                        return 10
                    if setting_name == "_calendar_height_weight":
                        if is_beginner_tool:
                            return 3.0
                        return 1.0 if is_submission else 6.0
                    return None

                def clear_event_draft(event_id):
                    for prefix in (
                        "calendar_draft_text", "calendar_draft_font_size",
                        "calendar_draft_font_size_manual",
                        "calendar_draft_max_lines", "calendar_draft_height_weight",
                        "calendar_draft_other_color", "calendar_draft_image_path",
                        "calendar_draft_remove_background",
                        *(f"calendar_draft_{name}" for name in BACKGROUND_SETTING_NAMES),
                    ):
                        st.session_state.pop(
                            f"{prefix}_{int(image_year)}_{int(image_month)}_{event_id}", None
                        )

                def background_key(kind, name, event_id):
                    """kind: saved / draft、name: BACKGROUND_SETTING_NAMES の要素。"""
                    return f"calendar_{kind}_{name}_{int(image_year)}_{int(image_month)}_{event_id}"

                def apply_background_settings(event_copy, event_id, use_draft):
                    """保存済み（編集中は下書き）の背景設定を予定データへ反映する。"""
                    if classify_event(event_copy) != "その他":
                        return
                    defaults = background_defaults()
                    for name, field in BACKGROUND_SETTING_FIELDS.items():
                        saved = st.session_state.get(background_key("saved", name, event_id), defaults[name])
                        value = (
                            st.session_state.get(background_key("draft", name, event_id), saved)
                            if use_draft else saved
                        )
                        if name == "bg_style":
                            value = "gradient" if value == "グラデーション" else "solid"
                        event_copy[field] = value

                # ---- 編集履歴：同じ月の前回の編集内容を読み込み、続きから修正できるようにする ----
                history_month = (int(image_year), int(image_month))
                history_loaded_key = f"calendar_history_loaded_{history_month[0]}_{history_month[1]}"
                history_info_key = f"calendar_history_info_{history_month[0]}_{history_month[1]}"
                history_fingerprint_key = f"calendar_history_fingerprint_{history_month[0]}_{history_month[1]}"
                if history_loaded_key not in st.session_state:
                    st.session_state[history_loaded_key] = True
                    with st.spinner("前回の編集履歴を確認中…"):
                        history = _load_calendar_history(*history_month)
                    if history and history.get("state"):
                        for key, value in history["state"].items():
                            if key not in st.session_state:
                                st.session_state[key] = value
                        st.session_state[history_info_key] = {
                            "saved_at": history.get("saved_at", ""),
                            "count": len(history["state"]),
                            "loaded": True,
                        }
                    st.session_state[history_fingerprint_key] = _calendar_state_fingerprint(
                        _calendar_history_state(*history_month)
                    )
                history_info = st.session_state.get(history_info_key)
                if history_info:
                    with st.container(border=True):
                        if history_info.get("loaded"):
                            st.markdown(
                                f"🕘 **{history_month[0]}年{history_month[1]}月の前回の編集内容を読み込みました。**"
                                f"続きから修正できます。（最終保存：{history_info.get('saved_at') or '不明'}）"
                            )
                        else:
                            st.markdown(
                                f"💾 **編集内容は自動保存されています**（最終保存：{history_info.get('saved_at')}）。"
                                "次回この月を開くと続きから修正できます。"
                            )
                        history_col1, history_col2 = st.columns(2)
                        with history_col1:
                            show_last_key = f"calendar_history_show_png_{history_month[0]}_{history_month[1]}"
                            if st.toggle("前回生成した画像を表示", key=show_last_key):
                                last_png = _read_history_blob(*history_month, "png")
                                if last_png:
                                    st.image(last_png, use_container_width=True)
                                else:
                                    st.caption("前回生成した画像は保存されていません。")
                        with history_col2:
                            if st.button(
                                "🗑️ 履歴を破棄して最初から編集",
                                key=f"calendar_history_reset_{history_month[0]}_{history_month[1]}",
                                help="この月の編集内容（文字・画像・背景など）をすべて初期状態に戻します。",
                            ):
                                month_marker = f"_{history_month[0]}_{history_month[1]}_"
                                for key in list(st.session_state.keys()):
                                    if isinstance(key, str) and key.startswith("calendar_") and month_marker in key:
                                        st.session_state.pop(key, None)
                                _delete_history_blobs(*history_month)
                                st.session_state[history_loaded_key] = True
                                st.session_state.pop(history_info_key, None)
                                st.session_state[history_fingerprint_key] = _calendar_state_fingerprint({})
                                st.rerun()
                else:
                    st.caption("💾 編集内容は自動で保存され、次回この月を開いたときに続きから修正できます。")

                st.markdown("### 🖼️ 画像プレビュー編集")
                st.caption(
                    "カレンダー画像内の予定を直接クリックすると、文字・画像・背景色を編集できます。"
                )
                target_key = f"calendar_text_edit_target_{int(image_year)}_{int(image_month)}"
                if target_key not in st.session_state or st.session_state[target_key] >= len(month_events):
                    st.session_state[target_key] = 0
                focus_key = f"calendar_editor_focus_{int(image_year)}_{int(image_month)}"
                if focus_key not in st.session_state:
                    st.session_state[focus_key] = "card"

                active_index = int(st.session_state[target_key])
                active_id = calendar_event_key(month_events[active_index], active_index)

                icon_memory_map = _icon_memory_map()

                def resolve_event_image(event_copy, saved_path):
                    """個別に選んだ画像 → 記憶済みの講師アイコン の順で使う画像を決める。"""
                    if saved_path == EVENT_IMAGE_NONE:
                        event_copy["instagram_url"] = ""  # 自動取得もしない
                        return None
                    return saved_path or remembered_event_image(event_copy, icon_memory_map)

                preview_events = []
                preview_event_images = {}
                event_index_by_key = {}
                for event_index, event in enumerate(month_events):
                    event_id = calendar_event_key(event, event_index)
                    event_index_by_key[event_id] = event_index
                    event_copy = event.copy()
                    event_copy["_calendar_image_key"] = event_id
                    text_key = f"calendar_saved_display_text_{int(image_year)}_{int(image_month)}_{event_id}"
                    draft_text_key = f"calendar_draft_text_{int(image_year)}_{int(image_month)}_{event_id}"
                    live_text = (
                        st.session_state.get(draft_text_key, st.session_state.get(text_key, event_display_text(event)))
                        if event_id == active_id else st.session_state.get(text_key, event_display_text(event))
                    )
                    event_copy["_calendar_display_text"] = st.session_state.get(
                        draft_text_key, live_text
                    ) if event_id == active_id else live_text
                    for setting_name, saved_prefix, draft_prefix in (
                        ("_calendar_font_size", "calendar_saved_font_size", "calendar_draft_font_size"),
                        ("_calendar_max_lines", "calendar_saved_max_lines", "calendar_draft_max_lines"),
                        ("_calendar_height_weight", "calendar_saved_height_weight", "calendar_draft_height_weight"),
                    ):
                        saved_key = f"{saved_prefix}_{int(image_year)}_{int(image_month)}_{event_id}"
                        draft_key = f"{draft_prefix}_{int(image_year)}_{int(image_month)}_{event_id}"
                        default_value = default_calendar_setting(event_copy, setting_name)
                        value = (
                            st.session_state.get(
                                draft_key,
                                st.session_state.get(saved_key, default_value),
                            )
                            if event_id == active_id
                            else st.session_state.get(saved_key, default_value)
                        )
                        event_copy[setting_name] = value
                        if setting_name == "_calendar_font_size":
                            draft_manual_key = (
                                f"calendar_draft_font_size_manual_{int(image_year)}_"
                                f"{int(image_month)}_{event_id}"
                            )
                            saved_manual_key = (
                                f"calendar_saved_font_size_manual_{int(image_year)}_"
                                f"{int(image_month)}_{event_id}"
                            )
                            event_copy["_calendar_font_size_manual"] = bool(
                                (event_id == active_id and st.session_state.get(draft_manual_key))
                                or st.session_state.get(saved_manual_key)
                                or value != default_value
                            )
                    apply_background_settings(event_copy, event_id, use_draft=event_id == active_id)
                    saved_image_path_key = f"calendar_event_library_path_{int(image_year)}_{int(image_month)}_{event_id}"
                    image_path = resolve_event_image(event_copy, st.session_state.get(saved_image_path_key))
                    if image_path:
                        image_data = _read_saved_asset(image_path)
                        if image_data:
                            preview_event_images[event_id] = image_data
                    saved_remove_background_key = (
                        f"calendar_saved_remove_background_{int(image_year)}_{int(image_month)}_{event_id}"
                    )
                    event_copy["_calendar_remove_background"] = bool(
                        st.session_state.get(saved_remove_background_key, False)
                    )
                    preview_events.append(event_copy)

                preview_png = _cached_calendar_preview(
                    preview_events,
                    int(image_year),
                    int(image_month),
                    {
                        category: st.session_state.get(f"calendar_color_{category}", default_color)
                        for category, default_color in DEFAULT_CATEGORY_STYLES.items()
                    },
                    preview_event_images,
                    CALENDAR_RENDERER_VERSION,
                )
                preview_column, editor_column = st.columns([3, 2], gap="large")
                with preview_column:
                    st.caption("予定をクリックして編集／ライブラリ画像を画像枠へドラッグして設定")
                    if CALENDAR_DRAG_AVAILABLE:
                        drag_assets = []
                        for asset_label, asset_path in _list_image_library()[:20]:
                            asset_data = _read_saved_asset(asset_path)
                            thumbnail = _library_thumbnail_data_uri(asset_data)
                            if thumbnail:
                                drag_assets.append({
                                    "label": asset_label,
                                    "path": asset_path,
                                    "src": thumbnail,
                                })
                        calendar_src = "data:image/png;base64," + base64.b64encode(preview_png).decode("ascii")
                        drag_value = calendar_drag_preview(
                            calendar_src,
                            drag_assets,
                            width=700,
                            key=f"calendar_drag_preview_{int(image_year)}_{int(image_month)}",
                        )
                        if drag_value and drag_value.get("nonce"):
                            processed_key = f"calendar_processed_drag_{int(image_year)}_{int(image_month)}"
                            if st.session_state.get(processed_key) != drag_value["nonce"]:
                                st.session_state[processed_key] = drag_value["nonce"]
                                clicked_hit = calendar_event_hit_at_point(
                                    preview_events,
                                    int(image_year),
                                    int(image_month),
                                    float(drag_value.get("x", -1)),
                                    float(drag_value.get("y", -1)),
                                )
                                clicked_event_key = clicked_hit.get("event_key", "")
                                if clicked_event_key in event_index_by_key:
                                    if drag_value.get("action") == "drop" and drag_value.get("path"):
                                        saved_path_key = (
                                            f"calendar_event_library_path_{int(image_year)}_"
                                            f"{int(image_month)}_{clicked_event_key}"
                                        )
                                        st.session_state[saved_path_key] = drag_value["path"]
                                        _touch_image_library_asset(drag_value["path"])
                                        _remember_event_image(
                                            month_events[event_index_by_key[clicked_event_key]],
                                            drag_value["path"],
                                        )
                                    else:
                                        if clicked_event_key != active_id:
                                            clear_event_draft(active_id)
                                        st.session_state[target_key] = event_index_by_key[clicked_event_key]
                                        st.session_state[focus_key] = (
                                            "image" if clicked_hit.get("region") == "image" else "text"
                                        )
                                    st.rerun()
                    elif IMAGE_COORDINATES_AVAILABLE:
                        preview_width = 700
                        click_value = streamlit_image_coordinates(
                            Image.open(io.BytesIO(preview_png)),
                            width=preview_width,
                            key=f"calendar_click_preview_{int(image_year)}_{int(image_month)}",
                        )
                        if click_value and "x" in click_value and "y" in click_value:
                            click_signature = repr(click_value)
                            processed_key = f"calendar_processed_click_{int(image_year)}_{int(image_month)}"
                            if st.session_state.get(processed_key) != click_signature:
                                st.session_state[processed_key] = click_signature
                                scale = 1080 / preview_width
                                clicked_hit = calendar_event_hit_at_point(
                                    preview_events,
                                    int(image_year),
                                    int(image_month),
                                    float(click_value["x"]) * scale,
                                    float(click_value["y"]) * scale,
                                )
                                clicked_event_key = clicked_hit.get("event_key", "")
                                if clicked_event_key in event_index_by_key:
                                    if clicked_event_key != active_id:
                                        clear_event_draft(active_id)
                                    st.session_state[target_key] = event_index_by_key[clicked_event_key]
                                    st.session_state[focus_key] = (
                                        "image" if clicked_hit.get("region") == "image" else "text"
                                    )
                                    st.rerun()
                    else:
                        st.image(preview_png, width=700)
                        st.warning(
                            "画像クリック機能の追加ライブラリが未導入です。requirements.txtを更新して再デプロイしてください。"
                        )

                with editor_column:
                    focused_index = int(st.session_state[target_key])
                    focused_event = month_events[focused_index]
                    focused_id = calendar_event_key(focused_event, focused_index)
                    event_label = (
                        f"{focused_event.get('date', '')} {focused_event.get('time', '')}｜"
                        f"{focused_event.get('_raw_summary', '') or focused_event.get('event_name', '')}"
                    )
                    if st.session_state[focus_key] == "image":
                        st.info(f"画像を選択：{event_label}")
                        saved_path_key = (
                            f"calendar_event_library_path_{int(image_year)}_{int(image_month)}_{focused_id}"
                        )
                        saved_remove_key = (
                            f"calendar_saved_remove_background_{int(image_year)}_{int(image_month)}_{focused_id}"
                        )
                        st.caption("画像の選択・削除・背景透過設定は自動保存されます。")
                        st.checkbox(
                            "画像の背景を透過する",
                            key=saved_remove_key,
                            help="チェックした予定の画像だけ、四隅からつながる単色背景を透明にします。",
                        )
                        _render_image_library_picker(
                            saved_path_key,
                            f"calendar_side_library_{int(image_year)}_{int(image_month)}_{focused_id}",
                            columns_count=5,
                            page_size=20,
                            on_selected=lambda path, event=focused_event: _remember_event_image(event, path),
                            remembered_path=remembered_event_image(focused_event, icon_memory_map),
                        )
                        memory_labels = event_icon_memory_labels(focused_event)
                        if memory_labels:
                            st.caption(
                                f"💡 選んだ画像は {'・'.join(memory_labels)} の画像として記憶され、"
                                "同じ講師・同じ種類の予定や翌月以降にも自動で設定されます。"
                                "違う場合は別の画像を選び直せば、記憶も置き換わります。"
                            )
                    elif st.session_state[focus_key] == "text":
                        st.info(f"予定を編集：{event_label}")
                        saved_text_key = f"calendar_saved_display_text_{int(image_year)}_{int(image_month)}_{focused_id}"
                        draft_text_key = f"calendar_draft_text_{int(image_year)}_{int(image_month)}_{focused_id}"
                        if draft_text_key not in st.session_state:
                            st.session_state[draft_text_key] = st.session_state.get(
                                saved_text_key, event_display_text(focused_event)
                            )
                        if LIVE_TEXTAREA_AVAILABLE:
                            live_text_value = live_textarea(
                                "表示文字（改行も反映）",
                                value=st.session_state[draft_text_key],
                                height=220,
                                debounce=300,
                                key=f"live_calendar_text_{int(image_year)}_{int(image_month)}_{focused_id}",
                            )
                            if live_text_value != st.session_state[draft_text_key]:
                                st.session_state[draft_text_key] = live_text_value
                                st.rerun()
                            st.caption(
                                "入力から約0.3秒後に左のプレビューへ自動反映されます。"
                                "確定する場合は保存してください。"
                            )
                        else:
                            st.text_area("表示文字（改行も反映）", height=220, key=draft_text_key)
                            st.warning(
                                "リアルタイム入力部品が未配置です。"
                                "live_textarea_componentフォルダ一式をGitHubへ追加してください。"
                            )
                        saved_font_key = f"calendar_saved_font_size_{int(image_year)}_{int(image_month)}_{focused_id}"
                        saved_lines_key = f"calendar_saved_max_lines_{int(image_year)}_{int(image_month)}_{focused_id}"
                        saved_weight_key = f"calendar_saved_height_weight_{int(image_year)}_{int(image_month)}_{focused_id}"
                        draft_font_key = f"calendar_draft_font_size_{int(image_year)}_{int(image_month)}_{focused_id}"
                        draft_font_manual_key = (
                            f"calendar_draft_font_size_manual_{int(image_year)}_"
                            f"{int(image_month)}_{focused_id}"
                        )
                        saved_font_manual_key = (
                            f"calendar_saved_font_size_manual_{int(image_year)}_"
                            f"{int(image_month)}_{focused_id}"
                        )
                        draft_lines_key = f"calendar_draft_max_lines_{int(image_year)}_{int(image_month)}_{focused_id}"
                        draft_weight_key = f"calendar_draft_height_weight_{int(image_year)}_{int(image_month)}_{focused_id}"
                        default_font_size = (
                            16
                            if classify_event(focused_event) in ("成果報告", "週報提出")
                            else 17
                        )
                        if draft_font_key not in st.session_state:
                            st.session_state[draft_font_key] = st.session_state.get(
                                saved_font_key, default_font_size
                            )
                        if draft_lines_key not in st.session_state:
                            st.session_state[draft_lines_key] = st.session_state.get(saved_lines_key, 10)
                        if draft_weight_key not in st.session_state:
                            st.session_state[draft_weight_key] = st.session_state.get(
                                saved_weight_key, default_height_weight(focused_index)
                            )
                        st.slider(
                            "文字サイズ", 8, 28, key=draft_font_key,
                            on_change=lambda key=draft_font_manual_key: st.session_state.__setitem__(key, True),
                        )
                        st.slider("最大行数", 1, 10, key=draft_lines_key)
                        st.slider("予定の縦幅比率", 0.5, 10.0, step=0.5, key=draft_weight_key)
                        st.caption("同じ日の他の予定との比率で縦幅が決まります。")
                        is_other_category = classify_event(focused_event) == "その他"
                        if is_other_category:
                            bg_draft = {
                                name: background_key("draft", name, focused_id)
                                for name in BACKGROUND_SETTING_NAMES
                            }
                            for name, default_value in background_defaults().items():
                                if bg_draft[name] not in st.session_state:
                                    st.session_state[bg_draft[name]] = st.session_state.get(
                                        background_key("saved", name, focused_id), default_value
                                    )
                            st.markdown("**この予定の背景**")
                            st.radio(
                                "塗り方", BACKGROUND_STYLE_OPTIONS,
                                key=bg_draft["bg_style"], horizontal=True,
                            )
                            if st.session_state[bg_draft["bg_style"]] == "グラデーション":
                                preset_key = f"calendar_bg_preset_{int(image_year)}_{int(image_month)}_{focused_id}"

                                def apply_gradient_preset(
                                    preset_key=preset_key, color1_key=bg_draft["other_color"],
                                    color2_key=bg_draft["other_color2"],
                                ):
                                    colors = GRADIENT_PRESETS.get(st.session_state.get(preset_key))
                                    if colors:
                                        st.session_state[color1_key], st.session_state[color2_key] = colors

                                st.selectbox(
                                    "プリセット", list(GRADIENT_PRESETS), key=preset_key,
                                    on_change=apply_gradient_preset,
                                    help="選ぶと下の2色に反映されます。そのあと色を微調整することもできます。",
                                )
                                color_col1, color_col2 = st.columns(2)
                                with color_col1:
                                    st.color_picker("開始色", key=bg_draft["other_color"])
                                with color_col2:
                                    st.color_picker("終了色", key=bg_draft["other_color2"])
                                st.radio(
                                    "向き", list(GRADIENT_DIRECTIONS),
                                    key=bg_draft["bg_direction"], horizontal=True,
                                    help="縦＝上→下、横＝左→右、斜め＝左上→右下、放射＝中心→外側",
                                )
                            else:
                                st.color_picker("この予定の背景色", key=bg_draft["other_color"])
                            st.checkbox(
                                "この背景を日全体（日付のマス）にも適用する",
                                key=bg_draft["apply_day_bg"],
                                help="同じ日に複数の予定でチェックした場合は、時間が早い予定の背景が使われます。",
                            )
                        if st.button("保存", key=f"save_calendar_text_edit_{focused_id}", type="primary"):
                            st.session_state[saved_text_key] = st.session_state[draft_text_key]
                            st.session_state[saved_font_key] = st.session_state[draft_font_key]
                            st.session_state[saved_font_manual_key] = bool(
                                st.session_state.get(draft_font_manual_key)
                                or st.session_state[draft_font_key] != default_font_size
                            )
                            st.session_state[saved_lines_key] = st.session_state[draft_lines_key]
                            st.session_state[saved_weight_key] = st.session_state[draft_weight_key]
                            if is_other_category:
                                for name in BACKGROUND_SETTING_NAMES:
                                    st.session_state[background_key("saved", name, focused_id)] = (
                                        st.session_state[bg_draft[name]]
                                    )
                            st.success("変更を保存しました。")
                    else:
                        st.info("左のカレンダーから編集したい予定をクリックしてください。")
                preview_rows = []
                for event_index, event in enumerate(month_events):
                    event_copy = event.copy()
                    event_id = calendar_event_key(event, event_index)
                    text_key = f"calendar_saved_display_text_{int(image_year)}_{int(image_month)}_{event_id}"
                    image_path_key = f"calendar_event_library_path_{int(image_year)}_{int(image_month)}_{event_id}"
                    event_copy["_calendar_display_text"] = st.session_state.get(
                        text_key, event_display_text(event)
                    )
                    event_copy["_calendar_image_key"] = event_id
                    remove_background_key = (
                        f"calendar_saved_remove_background_{int(image_year)}_{int(image_month)}_{event_id}"
                    )
                    event_copy["_calendar_remove_background"] = bool(
                        st.session_state.get(remove_background_key, False)
                    )
                    for setting_name, session_prefix in (
                        ("_calendar_font_size", "calendar_saved_font_size"),
                        ("_calendar_max_lines", "calendar_saved_max_lines"),
                        ("_calendar_height_weight", "calendar_saved_height_weight"),
                    ):
                        setting_key = f"{session_prefix}_{int(image_year)}_{int(image_month)}_{event_id}"
                        event_copy[setting_name] = st.session_state.get(
                            setting_key,
                            default_calendar_setting(event_copy, setting_name),
                        )
                        if setting_name == "_calendar_font_size":
                            default_font_size = default_calendar_setting(event_copy, setting_name)
                            saved_manual_key = (
                                f"calendar_saved_font_size_manual_{int(image_year)}_"
                                f"{int(image_month)}_{event_id}"
                            )
                            event_copy["_calendar_font_size_manual"] = (
                                bool(st.session_state.get(saved_manual_key))
                                or (
                                    setting_key in st.session_state
                                    and event_copy[setting_name] != default_font_size
                                )
                            )
                    apply_background_settings(event_copy, event_id, use_draft=False)
                    selected_path = resolve_event_image(event_copy, st.session_state.get(image_path_key))
                    if selected_path:
                        image_data = _read_saved_asset(selected_path)
                        if image_data:
                            event_images[event_id] = image_data
                            event_image_paths.append(selected_path)
                    render_month_events.append(event_copy)
                    preview_rows.append({
                        "日付": event_copy.get("date", ""),
                        "時間": event_copy.get("time", ""),
                        "カテゴリ": classify_event(event_copy),
                        "カレンダー表示テキスト": event_copy.get("_calendar_display_text", ""),
                        "Instagram": event_copy.get("instagram_url", ""),
                    })
                st.dataframe(preview_rows, use_container_width=True, height=260)

                # 確定済みの編集内容が変わっていたら履歴へ自動保存する。
                current_history_state = _calendar_history_state(*history_month)
                current_fingerprint = _calendar_state_fingerprint(current_history_state)
                if st.session_state.get(history_fingerprint_key) != current_fingerprint:
                    if _save_calendar_history(*history_month, current_history_state):
                        st.session_state[history_fingerprint_key] = current_fingerprint
                        st.session_state[history_info_key] = {
                            "saved_at": datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y-%m-%d %H:%M"),
                            "count": len(current_history_state),
                            "loaded": bool((st.session_state.get(history_info_key) or {}).get("loaded")),
                        }
                        st.toast("編集内容を履歴に保存しました", icon="💾")

                with st.expander("🗂️ 画像ライブラリを管理"):
                    st.caption("画像は最後に使用した順で表示されます。最大300件まで登録できます。")
                    management_assets = _list_image_library()
                    if not management_assets:
                        st.info("ライブラリに画像はまだありません。")
                    else:
                        management_page_size = 24
                        management_page_count = max(
                            1, (len(management_assets) + management_page_size - 1) // management_page_size
                        )
                        management_page = st.number_input(
                            "管理ページ", min_value=1, max_value=management_page_count,
                            value=1, step=1, key="calendar_library_management_page",
                        )
                        page_assets = management_assets[
                            (int(management_page) - 1) * management_page_size:
                            int(management_page) * management_page_size
                        ]
                        management_columns = st.columns(6)
                        for asset_index, (_, management_path) in enumerate(page_assets):
                            with management_columns[asset_index % 6]:
                                st.image(_read_saved_asset(management_path), use_column_width=True)
                                delete_key = hashlib.sha1(management_path.encode()).hexdigest()[:12]
                                if st.button(
                                    "削除", key=f"calendar_library_delete_{delete_key}",
                                    use_container_width=True,
                                ):
                                    try:
                                        _delete_image_library_asset(management_path)
                                        for key, value in list(st.session_state.items()):
                                            if key.startswith("calendar_event_library_path_") and value == management_path:
                                                st.session_state[key] = None
                                        st.rerun()
                                    except Exception as e:
                                        st.error(f"画像を削除できませんでした: {e}")

            st.markdown("**カテゴリ別の背景色**")
            category_colors = {}
            color_columns = st.columns(2)
            for idx, (category, default_color) in enumerate(DEFAULT_CATEGORY_STYLES.items()):
                with color_columns[idx % 2]:
                    category_colors[category] = st.color_picker(
                        category, default_color, key=f"calendar_color_{category}"
                    )

            category_illustrations = {}
            with st.expander("🎨 カテゴリ別イラスト（任意）"):
                st.caption(
                    "PNG・JPGを追加すると履歴に保存され、次回から選択だけで再利用できます。"
                    "カテゴリ画像は、講師画像が取得できない予定に使用します。"
                )

                asset_categories = list(DEFAULT_CATEGORY_STYLES)
                for category in asset_categories:
                    st.markdown(f"**{category}**")
                    history = _list_calendar_assets(category)
                    history_options = ["使用しない"] + [label for label, _ in history]
                    selected_history = st.selectbox(
                        f"{category}の履歴から選択",
                        history_options,
                        key=f"calendar_asset_history_{category}",
                    )
                    selected_data = None
                    if selected_history != "使用しない":
                        selected_index = history_options.index(selected_history) - 1
                        selected_data = _read_saved_asset(history[selected_index][1])

                    uploaded = st.file_uploader(
                        f"{category}の新しいイラストを追加",
                        type=["png", "jpg", "jpeg", "webp"],
                        key=f"calendar_illustration_{category}",
                    )
                    if uploaded is not None:
                        saved_path = _save_calendar_asset(category, uploaded)
                        selected_data = uploaded.getvalue()
                        if saved_path:
                            st.caption(f"✅ 履歴に保存済み：{uploaded.name}")

                    if selected_data:
                        category_illustrations[category] = selected_data

            use_instagram = st.checkbox(
                "Instagramリンクから講師アイコンの自動取得を試す",
                value=True,
                help=(
                    "Instagram側の制限により取得できない場合は、カテゴリ別イラストへ自動で切り替わります。"
                    "一度画像を貼り付け・選択した講師は、次回からその画像が自動で使われます。"
                ),
            )
            st.caption(
                "講師画像を取得するには、Googleカレンダー予定の説明欄へ講師のInstagramプロフィールURLを"
                "単独の行で入力し、予定を再取得してください。上の一覧の「Instagram」列にURLが表示されれば取得対象です。"
            )

            if st.button("🎨 カレンダー画像を生成", type="primary", disabled=not month_events):
                for used_image_path in set(event_image_paths):
                    _touch_image_library_asset(used_image_path)
                instagram_images = {}
                failed_instagram = 0
                if use_instagram:
                    # 画像を選択済み・講師アイコンを記憶済みの予定は取得不要。
                    instagram_urls = sorted({
                        str(event.get("instagram_url", "") or "").strip()
                        for event in render_month_events
                        if event.get("instagram_url") and event.get("_calendar_image_key") not in event_images
                    })
                    with st.spinner(f"Instagram画像を取得中…（0/{len(instagram_urls)}）"):
                        for instagram_url in instagram_urls:
                            try:
                                image_data = _cached_instagram_profile_image(instagram_url)
                            except LookupError:
                                image_data = None
                            if image_data:
                                instagram_images[instagram_url] = image_data
                            else:
                                failed_instagram += 1
                try:
                    png_data = generate_calendar_image(
                        render_month_events,
                        int(image_year),
                        int(image_month),
                        category_colors=category_colors,
                        category_illustrations=category_illustrations,
                        instagram_images=instagram_images,
                        event_images=event_images,
                    )
                    st.session_state["calendar_image_png"] = png_data
                    _write_history_blob(int(image_year), int(image_month), "png", png_data, "image/png")
                    st.session_state["calendar_image_name"] = f"{int(image_year)}年{int(image_month)}月_わくわく予定カレンダー.png"
                    if failed_instagram:
                        st.warning(
                            f"Instagram画像は{failed_instagram}件取得できなかったため、"
                            "登録したイラストまたは画像なしで生成しました。"
                            "プレビューで予定の画像枠をクリックし、アイコンを貼り付けると"
                            "講師ごとに記憶され、次回から自動で使われます。"
                        )
                    st.success("カレンダー画像を生成しました。")
                except Exception as e:
                    st.error(f"画像の生成に失敗しました: {e}")

            if st.session_state.get("calendar_image_png"):
                st.image(st.session_state["calendar_image_png"], use_container_width=True)
                st.download_button(
                    "📥 PNG画像をダウンロード",
                    data=st.session_state["calendar_image_png"],
                    file_name=st.session_state.get("calendar_image_name", "calendar.png"),
                    mime="image/png",
                )
    tab_idx += 1

with tabs[tab_idx]:
    st.markdown("**イベント情報を手動で入力**")
    _template_records_for_select = _load_template_records()
    _event_type_options = sorted(set([rec["event_type"] for rec in _template_records_for_select])) or [
                "ジャンル特化グルコン（事前告知）", "ジャンル特化グルコン（間もなく開始）",
                "万垢生限定オン会（事前告知）", "万垢生限定オン会（間もなく開始）",
                "生徒対談（事前告知）", "生徒対談（間もなく開始）",
                "講師対談（事前告知）", "講師対談（間もなく開始）",
                "オン会（事前告知）", "オン会（間もなく開始）",
            ]
    col1, col2 = st.columns(2)
    with col1:
        manual_event_type = st.selectbox(
            "イベント種別",
            _event_type_options,
        )
        manual_date = st.text_input("開催日", placeholder="例: 1/31")
        manual_time = st.text_input("開始時間", placeholder="例: 12:00")
    with col2:
        manual_genre = st.text_input("ジャンル（グルコンの場合）", placeholder="例: レシピジャンル")
        manual_teacher = st.text_input("講師名", placeholder="例: アカウント名")
        manual_instagram = st.text_input("Instagramリンク", placeholder="https://www.instagram.com/...")

tab_idx += 1
with tabs[tab_idx]:
    st.markdown("**📝 テンプレート管理**")
    st.caption("テンプレートの追加・修正・削除はGoogleスプレッドシートで行います。リロード時に最新版を自動取得し、すぐ反映したい場合は「ツールへ反映」を押してください。")

    link_col, sync_col = st.columns([1, 1])
    with link_col:
        st.markdown(f"[📊 Googleスプレッドシートを開く]({TEMPLATE_SHEET_URL})")
    with sync_col:
        if st.button("🔄 スプレッドシートの変更をツールへ反映", type="primary", use_container_width=True):
            try:
                creds_dict = st.session_state.get("google_credentials")
                if not creds_dict:
                    raise RuntimeError("先に「Googleカレンダーと連携」からGoogleに連携してください。")
                creds = dict_to_credentials(creds_dict)
                creds, updated = refresh_credentials_if_needed(creds)
                if updated:
                    st.session_state["google_credentials"] = updated
                synced_count = _sync_templates_from_google_sheet(creds)
                updated_at = datetime.now(ZoneInfo("Asia/Tokyo")).strftime("%Y/%m/%d %H:%M:%S")
                st.session_state["template_sheet_synced_at"] = updated_at
                st.session_state["template_sheet_sync_message"] = (
                    f"テンプレートと判定ルールを{synced_count}件反映しました。"
                )
                st.session_state["template_sheet_auto_loaded"] = True
                st.session_state.pop("template_sheet_auto_error", None)
                st.rerun()
            except Exception as e:
                st.error(f"スプレッドシートの反映に失敗しました: {e}")

    if st.session_state.get("template_sheet_synced_at"):
        message = st.session_state.get("template_sheet_sync_message", "")
        st.info(f"{message} 最終反映：{st.session_state['template_sheet_synced_at']}")
    if st.session_state.get("template_sheet_auto_error"):
        st.warning(
            "リロード時の自動取得に失敗しました。Google連携を確認して、"
            "「スプレッドシートの変更をツールへ反映」を押してください。\n\n"
            f"詳細: {st.session_state['template_sheet_auto_error']}"
        )

    st.markdown(
        "**スプレッドシートの列**  \n"
        "A列 `event_type`：イベント種別名　/　"
        "B列 `template`：メッセージ本文　/　"
        "C列 `channels`：配信先（複数はカンマ区切り）　/　"
        "D列 `match_keywords`：判定キーワード（カンマ区切りはAND、`|`区切りはOR）　/　"
        "E列 `delivery_time`：配信時刻　/　"
        "F列 `delivery_day`：配信日（`当日` または `前日`）"
    )

    st.caption(
        "例：フォロワー別グルコンは `フォロワー別,グルコン`、通常のグルコンは `グルコン`。"
        "複数キーワードのルールが自動的に優先されます。配信日は `当日` または `前日`、"
        "配信時刻は `08:00`、`18:00`、`15分前` の形式で設定できます。"
    )

    template_records = _load_template_records()
    st.subheader("現在ツールに反映中のテンプレート")
    if template_records:
        for i, rec in enumerate(template_records):
            event_type = rec["event_type"]
            body = rec["template"]
            channels = rec.get("channels", "")
            match_keywords = rec.get("match_keywords", "") or "（設定なし）"
            delivery_time = rec.get("delivery_time", "") or "（イベント種別から自動判定）"
            delivery_day = rec.get("delivery_day", "") or "（イベント種別から自動判定）"
            with st.expander(f"**{event_type}**｜配信先：{channels}"):
                st.caption(f"判定キーワード：{match_keywords}")
                st.caption(f"配信日：{delivery_day}｜配信時刻：{delivery_time}")
                st.text_area("本文プレビュー", body, height=240, key=f"preview_{i}", disabled=True)
    else:
        st.warning("反映中のテンプレートがありません。")

    st.subheader("CSVでダウンロード")
    if template_records:
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=TEMPLATE_CSV_FIELDS)
        w.writeheader()
        for rec in template_records:
            w.writerow(rec)
        csv_bytes = buf.getvalue().encode("utf-8-sig")
        st.download_button("現在のテンプレート一式をCSVでダウンロード", csv_bytes, file_name="templates.csv", mime="text/csv; charset=utf-8", key="dl_templates_csv")
        st.caption("バックアップ用です。通常の編集・追加・削除はGoogleスプレッドシートで行います。")

if st.button("📝 告知文を生成", type="primary", key="btn_generate"):
    event_data = {
        "event_type": manual_event_type,
        "date": manual_date,
        "time": manual_time,
    }
    if manual_genre:
        event_data["genre"] = manual_genre
    if manual_teacher:
        event_data["teacher_name"] = manual_teacher
    if manual_instagram:
        event_data["instagram_url"] = manual_instagram
    if not manual_date or not manual_time:
        st.warning("開催日と開始時間は必須です")
        event_data = None

    if event_data:
        try:
            generator = AnnouncementGenerator()
            is_valid, errors = _validate_announcement_event(generator, event_data)
            if not is_valid:
                st.warning("入力情報に不備があります")
                for err in errors:
                    st.write(f"• {err}")
            else:
                items = _generate_announcement_items(generator, event_data)
                if items:
                    st.success("告知文を生成しました！")
                    for item_idx, item in enumerate(items):
                        st.text_area(
                            f"生成された告知文｜配信先：{item['channel']}",
                            item["message"],
                            height=400,
                            key=f"announcement_output_{item_idx}",
                        )
                    st.caption("💡 上のテキストを選択して Ctrl+C（Mac: Cmd+C）でコピーできます")
                else:
                    st.error("告知文の生成に失敗しました")
        except Exception as e:
            st.error(f"エラー: {e}")
            import traceback
            st.code(traceback.format_exc())

st.divider()
st.markdown("""
**利用可能なテンプレート**
- ジャンル特化グルコン（当日告知）
- 万垢生限定オン会（当日告知）
- 生徒対談（当日告知）
- 講師対談（当日告知）
- オン会（当日告知）
- 月全体の案内文（Googleカレンダー連携タブで「月全体の案内文を生成」）
- **テンプレート管理**タブで特別講義など新しい種別を追加できます
""")
