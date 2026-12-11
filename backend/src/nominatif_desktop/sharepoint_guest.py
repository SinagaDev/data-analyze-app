from __future__ import annotations

import email.message
import html
import json
import re
import time
from collections import deque
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Iterator
from urllib.parse import parse_qs, parse_qsl, quote, urlencode, urljoin, urlsplit, urlunsplit

import httpx

@dataclass(frozen=True)
class RemoteFile:
    item_id: str
    name: str
    size: int
    version: str
    path: str
    mime_type: str
    drive_id: str | None = None
    provider_path: str | None = None
    download_url: str | None = None


class GuestClient:
    def __init__(self):
        self.client = httpx.Client(timeout=httpx.Timeout(120, connect=20), follow_redirects=False, headers={"User-Agent": "Mozilla/5.0 (compatible; NominatifAnalyst/1.0)"})

    def _enumerate_guest_sharepoint(self, source_url: str) -> Iterator[RemoteFile]:
        parsed = urlsplit(source_url)
        if parsed.scheme != "https" or not (parsed.hostname or "").lower().endswith(".sharepoint.com"):
            raise ValueError("Tautan Guest harus memakai HTTPS pada host SharePoint.")
        current_url = source_url
        for _ in range(6):
            page = self.client.get(current_url, follow_redirects=False)
            if not page.is_redirect:
                page.raise_for_status()
                break
            current_url = urljoin(current_url, page.headers.get("location", ""))
            redirect = urlsplit(current_url)
            if redirect.scheme != "https" or redirect.username or redirect.password or redirect.hostname != parsed.hostname:
                raise ValueError("Tautan Guest dialihkan ke host yang tidak dikenal.")
        else:
            raise ValueError("Terlalu banyak pengalihan SharePoint.")
        final_url = urlsplit(str(page.url))
        host = (final_url.hostname or "").lower()
        if final_url.scheme != "https" or not host.endswith(".sharepoint.com") or host != (parsed.hostname or "").lower():
            raise ValueError("Tautan Guest dialihkan ke host SharePoint yang tidak dikenal.")
        query = parse_qs(final_url.query)
        target_path = query.get("id", [""])[0].rstrip("/")
        resource_id = query.get("resid", [""])[0]
        fields = _sharepoint_public_fields(page.text)
        library_path = fields.get("listUrl", "").rstrip("/")
        if not target_path and not resource_id and query.get("sourcedoc"):
            direct_file = self._guest_sharepoint_direct_file(source_url, page.text, host)
            if direct_file:
                yield direct_file
                return
        if target_path and library_path and target_path.startswith(library_path + "/"):
            relative_item_path = target_path[len(library_path) + 1:]
            if any(part in {"", ".", ".."} or "\\" in part for part in relative_item_path.split("/")):
                raise ValueError("Path pada tautan Guest tidak valid.")
        elif resource_id and not any(char in resource_id for char in "\\/\r\n"):
            relative_item_path = ""
        else:
            raise ValueError("Tautan Guest tidak berisi path folder atau identitas file publik yang valid.")

        drive_url = fields.get(".driveUrl", "").rstrip("/")
        access_token = fields.get(".driveAccessToken", "")
        drive_parts = urlsplit(drive_url)
        drive_host = (drive_parts.hostname or "").lower()
        if (drive_parts.scheme != "https" or drive_parts.username or drive_parts.password
                or drive_host not in {"api.onedrive.com", host} or drive_parts.query or drive_parts.fragment):
            raise RuntimeError("SharePoint tidak memberikan endpoint Guest yang valid.")
        if not access_token or len(access_token) > 16_384 or any(char in access_token for char in "\r\n"):
            raise RuntimeError("SharePoint tidak memberikan token Guest yang valid.")

        request_url = (
            f"{drive_url}/items/{quote(resource_id, safe='')}?{access_token}"
            if not relative_item_path else
            f"{drive_url}/root:/{quote(relative_item_path, safe='/')}?{access_token}"
        )
        root = self._request_guest_json(request_url, drive_host)
        root_name = str(root.get("name") or PurePosixPath(relative_item_path or resource_id).name)
        if root.get("file") is not None:
            yield self._guest_remote_file(root, root_name, root_name, host)
            return
        if root.get("folder") is None or not root.get("id"):
            raise ValueError("Tautan Guest harus menunjuk ke folder atau file XLSX/CSV.")

        pending = deque([(str(root["id"]), root_name)])
        visited: set[str] = set()
        total_items = 0
        while pending:
            folder_id, parent_path = pending.popleft()
            if folder_id in visited:
                continue
            visited.add(folder_id)
            next_url = f"{drive_url}/items/{quote(folder_id, safe='')}/children?{access_token}"
            while next_url:
                result = self._request_guest_json(next_url, drive_host)
                for item in result.get("value", []):
                    total_items += 1
                    if total_items > 200_000:
                        raise RuntimeError("Folder Guest berisi terlalu banyak item untuk satu sinkronisasi.")
                    name = str(item.get("name") or "")
                    item_id = str(item.get("id") or "")
                    if not name or not item_id:
                        continue
                    path = str(PurePosixPath(parent_path) / name)
                    if item.get("folder") is not None:
                        pending.append((item_id, path))
                    elif item.get("file") is not None:
                        yield self._guest_remote_file(item, name, path, host)
                next_url = result.get("@odata.nextLink")
                if next_url:
                    _validate_guest_api_url(next_url, drive_host)


    def _guest_sharepoint_direct_file(self, source_url: str, landing_page: str, host: str) -> RemoteFile | None:
        """Resolve classic Office Guest links that expose no public-drive metadata."""
        parsed = urlsplit(source_url)
        query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        query["download"] = "1"
        download_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), ""))
        with self.client.stream("GET", download_url, follow_redirects=False) as response:
            response.raise_for_status()
            final_host = (urlsplit(str(response.url)).hostname or "").lower()
            if final_host != host:
                raise RuntimeError("SharePoint memberikan tautan unduh Guest dari host yang tidak dikenal.")
            content_type = response.headers.get("content-type", "").split(";", 1)[0].lower()
            if content_type in {"text/html", "application/xhtml+xml"}:
                return None
            name = _guest_sharepoint_filename(response.headers.get("content-disposition", ""), landing_page)
            if not name or not PurePosixPath(name).suffix:
                return None
            size = int(response.headers.get("content-length") or 0)
            version = str(response.headers.get("etag") or response.headers.get("last-modified") or size)
            return RemoteFile(
                str(parse_qs(urlsplit(str(response.url)).query).get("sourcedoc", [""])[0] or name),
                name, size, version, name, content_type, download_url=str(response.url),
            )


    def _request_guest_json(self, url: str, drive_host: str) -> dict:
        _validate_guest_api_url(url, drive_host)
        for attempt in range(5):
            response = self.client.get(url)
            if response.status_code == 429 or response.status_code in {500, 502, 503, 504}:
                retry_after = response.headers.get("Retry-After", "")
                try:
                    delay = min(max(float(retry_after), 1), 120) if retry_after else min(2 ** attempt, 30)
                except ValueError:
                    delay = min(2 ** attempt, 30)
                time.sleep(delay)
                continue
            response.raise_for_status()
            payload = response.json()
            if not isinstance(payload, dict):
                raise RuntimeError("SharePoint mengembalikan metadata Guest dengan format tidak dikenal.")
            return payload
        raise RuntimeError("SharePoint membatasi permintaan Guest berulang kali; coba lagi beberapa saat kemudian.")


    @staticmethod
    def _guest_remote_file(item: dict, name: str, path: str, source_host: str) -> RemoteFile:
        download_url = str(item.get("@content.downloadUrlNoAuth") or item.get("@content.downloadUrl") or "")
        if not download_url:
            raise RuntimeError("SharePoint tidak memberikan tautan unduh Guest untuk salah satu file.")
        _validate_guest_download_url(download_url, source_host)
        size = int(item.get("size") or 0)
        version = str(item.get("eTag") or item.get("cTag") or item.get("lastModifiedDateTime") or size)
        mime_type = str((item.get("file") or {}).get("mimeType") or "")
        return RemoteFile(str(item.get("id") or path), name, size, version, path, mime_type,
                          download_url=download_url)


def _sharepoint_public_fields(page: str) -> dict[str, str]:
    """Read only required public-drive fields; never log this page or its tokens."""
    fields = {}
    for name in ("listUrl", ".driveUrl", ".driveAccessToken"):
        match = re.search(r'"' + re.escape(name) + r'"\s*:\s*("(?:\\.|[^"\\])*")', page)
        if match:
            try:
                value = json.loads(match.group(1))
            except json.JSONDecodeError:
                continue
            if isinstance(value, str):
                fields[name] = value
    return fields


def _guest_sharepoint_filename(content_disposition: str, page: str) -> str:
    disposition = email.message.Message()
    disposition["content-disposition"] = content_disposition
    filename = disposition.get_filename() or ""
    if filename:
        return PurePosixPath(filename.replace("\\", "/")).name

    title = re.search(r"<title[^>]*>(.*?)</title\s*>", page, re.IGNORECASE | re.DOTALL)
    if not title:
        return ""
    filename = html.unescape(re.sub(r"<[^>]+>", "", title.group(1))).strip()
    filename = re.sub(r"\s*[-|]\s*(?:Microsoft\s+)?Excel\s*$", "", filename, flags=re.IGNORECASE).strip()
    return PurePosixPath(filename.replace("\\", "/")).name


def _validate_guest_api_url(url: str, expected_host: str) -> None:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    if (parsed.scheme != "https" or parsed.username or parsed.password
            or host != expected_host or parsed.fragment):
        raise RuntimeError("SharePoint memberikan URL metadata Guest yang tidak valid.")


def _validate_guest_download_url(url: str, source_host: str) -> None:
    parsed = urlsplit(url)
    host = (parsed.hostname or "").lower()
    trusted = (
        host == source_host or host == "api.onedrive.com"
        or host.endswith(".sharepoint.com") or host.endswith(".sharepointonline.com")
        or host.endswith(".1drv.com")
    )
    if parsed.scheme != "https" or parsed.username or parsed.password or not trusted:
        raise RuntimeError("SharePoint memberikan URL unduhan Guest yang tidak aman.")
