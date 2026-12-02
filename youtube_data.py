from datetime import datetime, time, timedelta, timezone
import json
import re
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen
from zoneinfo import ZoneInfo

API_ROOT = "https://www.googleapis.com/youtube/v3/"
JAKARTA = ZoneInfo("Asia/Jakarta")
VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
CHANNEL_ID = re.compile(r"UC[A-Za-z0-9_-]{22}")
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}

ERRORS = {
    "commentsDisabled": "Komentar dinonaktifkan untuk video ini.",
    "quotaExceeded": "Kuota YouTube Data API habis.",
    "dailyLimitExceeded": "Kuota harian YouTube Data API habis.",
    "rateLimitExceeded": "Batas permintaan sementara tercapai. Coba lagi nanti.",
    "keyInvalid": "API key tidak valid. Periksa konfigurasi Streamlit Secrets.",
    "API_KEY_INVALID": "API key tidak valid. Periksa konfigurasi Streamlit Secrets.",
    "accessNotConfigured": "Aktifkan YouTube Data API v3 di Google Cloud.",
    "SERVICE_DISABLED": "Aktifkan YouTube Data API v3 di Google Cloud.",
    "videoNotFound": "Video tidak tersedia atau tidak dapat diakses.",
    "forbidden": "YouTube menolak akses. Periksa izin API key atau ketersediaan konten.",
}


class YoutubeError(Exception):
    def __init__(self, message, reason=""):
        self.reason = reason
        super().__init__(message)


def youtube_url(value):
    return urlsplit(value if "://" in value else f"https://{value}")


def video_id(value):
    value = value.strip()
    if VIDEO_ID.fullmatch(value):
        return value
    url = youtube_url(value)
    parts = url.path.strip("/").split("/")
    identifier = ""
    if url.hostname == "youtu.be":
        identifier = parts[0]
    elif url.hostname in YOUTUBE_HOSTS:
        if parts[0] == "watch":
            identifier = parse_qs(url.query).get("v", [""])[0]
        elif len(parts) > 1 and parts[0] in {"shorts", "live", "embed"}:
            identifier = parts[1]
    if VIDEO_ID.fullmatch(identifier):
        return identifier
    raise ValueError("Masukkan ID atau link video YouTube, Shorts, atau Live yang valid.")


def channel_filter(value):
    value = value.strip().rstrip("/")
    if CHANNEL_ID.fullmatch(value):
        return {"id": value}
    if re.fullmatch(r"@[^/\s?#]+", value):
        return {"forHandle": value}
    url = youtube_url(value)
    parts = url.path.strip("/").split("/")
    if url.hostname in YOUTUBE_HOSTS:
        if re.fullmatch(r"@[^/\s?#]+", parts[0]):
            return {"forHandle": parts[0]}
        if len(parts) > 1 and parts[0] == "channel" and CHANNEL_ID.fullmatch(parts[1]):
            return {"id": parts[1]}
        if len(parts) > 1 and parts[0] == "user" and parts[1]:
            return {"forUsername": parts[1]}
    raise ValueError("Masukkan @handle, ID channel, atau link channel YouTube yang valid.")


def date_bounds(period):
    if period is None:
        return None, None
    start, end = period
    if start > end:
        raise ValueError("Tanggal awal harus sebelum atau sama dengan tanggal akhir.")
    return (
        datetime.combine(start, time.min, JAKARTA),
        datetime.combine(end + timedelta(days=1), time.min, JAKARTA),
    )


def utc_string(value):
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def in_period(timestamp, bounds):
    start, end = bounds
    if start is None:
        return True
    return bool(timestamp) and start <= datetime.fromisoformat(timestamp.replace("Z", "+00:00")) < end


def read_count(values, field):
    value = values.get(field)
    return int(value) if value is not None else None


def thumbnail(snippet):
    images = snippet.get("thumbnails", {})
    return next((images[size].get("url", "") for size in ("high", "medium", "default") if size in images), "")


def normalize_video(item):
    snippet, stats = item.get("snippet", {}), item.get("statistics", {})
    return {
        "video_id": item["id"],
        "title": snippet.get("title", ""),
        "channel": snippet.get("channelTitle", ""),
        "published_at": snippet.get("publishedAt"),
        "thumbnail": thumbnail(snippet),
        "duration": item.get("contentDetails", {}).get("duration", ""),
        "views": read_count(stats, "viewCount"),
        "likes": read_count(stats, "likeCount"),
        "comments": read_count(stats, "commentCount"),
        "url": f'https://www.youtube.com/watch?v={item["id"]}',
    }


def normalize_comment(item, identifier):
    snippet = item["snippet"]
    return {
        "comment_id": item["id"],
        "parent_id": snippet.get("parentId", ""),
        "video_id": identifier,
        "published_at": snippet.get("publishedAt"),
        "author": snippet.get("authorDisplayName", ""),
        "text": snippet.get("textDisplay", ""),
        "likes": read_count(snippet, "likeCount"),
    }


class YouTube:
    def __init__(self, key):
        self.key = key

    def request(self, resource, **params):
        url = API_ROOT + resource + "?" + urlencode({**params, "key": self.key})
        try:
            with urlopen(url, timeout=20) as response:
                return json.load(response)
        except HTTPError as error:
            try:
                payload = json.load(error).get("error", {})
            except (ValueError, OSError):
                payload = {}
            reasons = [item.get("reason", "") for item in payload.get("errors", [])]
            reasons.extend(item.get("reason", "") for item in payload.get("details", []))
            reason = next((value for value in reasons if value in ERRORS), "")
            raise YoutubeError(ERRORS.get(reason, f"YouTube mengembalikan HTTP {error.code}."), reason) from None
        except (URLError, TimeoutError, OSError, ValueError):
            raise YoutubeError("Koneksi ke YouTube gagal atau respons tidak dapat dibaca. Coba lagi.") from None

    def pages(self, resource, **params):
        while True:
            page = self.request(resource, **params)
            yield from page.get("items", [])
            token = page.get("nextPageToken")
            if not token:
                return
            params["pageToken"] = token

    def channel(self, **filters):
        rows = self.request("channels", part="snippet,statistics,contentDetails", **filters).get("items", [])
        if not rows:
            raise YoutubeError("Channel tidak ditemukan atau tidak tersedia.")
        item = rows[0]
        snippet, stats = item.get("snippet", {}), item.get("statistics", {})
        return {
            "id": item["id"],
            "title": snippet.get("title", ""),
            "description": snippet.get("description", ""),
            "thumbnail": thumbnail(snippet),
            "subscribers": None if stats.get("hiddenSubscriberCount") else read_count(stats, "subscriberCount"),
            "views": read_count(stats, "viewCount"),
            "videos": read_count(stats, "videoCount"),
            "upload_list": item.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads"),
        }

    def videos(self, identifiers):
        unique_ids = list(dict.fromkeys(identifiers))
        videos_by_id = {}
        for offset in range(0, len(unique_ids), 50):
            batch = unique_ids[offset:offset + 50]
            result = self.request("videos", id=",".join(batch), part="snippet,statistics,contentDetails")
            videos_by_id.update((item["id"], normalize_video(item)) for item in result.get("items", []))
        return [videos_by_id[identifier] for identifier in unique_ids if identifier in videos_by_id]

    def uploads(self, playlist, limit, bounds):
        if not playlist:
            return [], False
        ids = []
        for item in self.pages("playlistItems", part="contentDetails,snippet", playlistId=playlist, maxResults=50):
            details = item.get("contentDetails", {})
            if not details.get("videoId") or not in_period(details.get("videoPublishedAt"), bounds):
                continue
            ids.append(details["videoId"])
            if len(ids) > limit:
                break
        return [row for row in self.videos(ids[:limit]) if in_period(row["published_at"], bounds)], len(ids) > limit

    def search(self, keyword, limit, bounds, order):
        params = {"q": keyword, "part": "snippet", "type": "video", "maxResults": limit, "order": order}
        if bounds[0]:
            params.update(publishedAfter=utc_string(bounds[0]), publishedBefore=utc_string(bounds[1]))
        response = self.request("search", **params)
        ids = [item["id"]["videoId"] for item in response.get("items", [])]
        return [row for row in self.videos(ids) if in_period(row["published_at"], bounds)], bool(response.get("nextPageToken"))

    def comments(self, identifier, limit, order, include_replies):
        rows = []
        truncated = False
        try:
            for thread in self.pages(
                "commentThreads", part="snippet", videoId=identifier,
                maxResults=100, textFormat="plainText", order=order,
            ):
                if len(rows) == limit:
                    truncated = True
                    break
                item = thread["snippet"]["topLevelComment"]
                rows.append(normalize_comment(item, identifier))
                if include_replies and thread["snippet"].get("totalReplyCount"):
                    for reply in self.pages(
                        "comments", part="snippet", parentId=item["id"], maxResults=100, textFormat="plainText",
                    ):
                        if len(rows) == limit:
                            truncated = True
                            break
                        rows.append(normalize_comment(reply, identifier))
                if truncated:
                    break
        except YoutubeError as error:
            return rows, str(error)
        if truncated:
            return rows, f"Batas {limit} baris tercapai. Masih ada komentar atau balasan yang belum diambil."
        return rows, ""
