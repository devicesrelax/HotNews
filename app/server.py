import asyncio
import json
import mimetypes
import socket
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from app.ai_service import generate_daily_digest, summarize_single_article
from app.collector import collect_all_sources, sync_state
from app.config import STATIC_DIR
from app.database import (
    add_keyword_rule,
    add_source,
    delete_keyword_rule,
    delete_source,
    get_article_by_id,
    get_conn,
    get_settings,
    get_sidebar_summary,
    init_db,
    list_digests,
    list_keyword_rules,
    list_sources,
    mark_all_read,
    mark_article_state,
    query_articles,
    update_settings,
    update_source,
)
from app.extractor import extract_clean_article, strip_html_to_text
from app.hotness import recompute_clusters_and_scores
from app.http_client import format_network_error


class AsyncWorkerLoop:
    """Dedicated background asyncio event loop for async HTTP tasks & scheduler."""

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, name="HotNewsAsyncLoop", daemon=True)
        self.thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def run_sync(self, coro, timeout: float = 45.0) -> Any:
        fut = asyncio.run_coroutine_threadsafe(coro, self.loop)
        return fut.result(timeout=timeout)

    def fire_and_forget(self, coro) -> None:
        asyncio.run_coroutine_threadsafe(coro, self.loop)


async_worker = AsyncWorkerLoop()


class BackgroundSyncScheduler:
    """Periodically triggers news collection based on user settings."""

    def __init__(self) -> None:
        self._stop_event = threading.Event()
        self._last_run_monotonic = 0.0
        self._thread: Optional[threading.Thread] = None

    def start(self, initial_sync: bool = True) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(
            target=self._loop, args=(initial_sync,), name="HotNewsScheduler", daemon=True
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()

    def trigger_now(self, source_id: Optional[int] = None) -> None:
        self._last_run_monotonic = time.monotonic()
        async_worker.fire_and_forget(collect_all_sources(source_id=source_id))

    def _loop(self, initial_sync: bool) -> None:
        if initial_sync:
            time.sleep(1.2)
            if not self._stop_event.is_set():
                self.trigger_now()

        while not self._stop_event.wait(15.0):
            try:
                settings = get_settings()
                interval_min = max(5, int(settings.get("refresh_interval_minutes", "20") or 20))
                if (time.monotonic() - self._last_run_monotonic) >= interval_min * 60:
                    self.trigger_now()
            except Exception:
                pass


scheduler = BackgroundSyncScheduler()


def _sync_status_dict() -> dict:
    return {
        "is_syncing": sync_state.is_syncing,
        "last_sync_at": sync_state.last_sync_at,
        "last_new_count": sync_state.last_new_count,
        "error_count": sync_state.error_count,
        "proxy_auth_needed": sync_state.proxy_auth_needed,
        "progress_text": sync_state.progress_text,
    }


class HotNewsRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Quiet console logs in desktop mode
        return

    def _send_json(self, data: Any, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, file_path: Path) -> None:
        if not file_path.exists() or not file_path.is_file():
            self._send_json({"error": "Not found"}, status=404)
            return
        content = file_path.read_bytes()
        mime, _ = mimetypes.guess_type(str(file_path))
        if file_path.suffix == ".js":
            mime = "application/javascript; charset=utf-8"
        elif file_path.suffix == ".css":
            mime = "text/css; charset=utf-8"
        elif file_path.suffix == ".html":
            mime = "text/html; charset=utf-8"
        elif file_path.suffix == ".svg":
            mime = "image/svg+xml"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(content)

    def _read_json_body(self) -> dict:
        length = int(self.headers.get("Content-Length", "0") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)

        try:
            if path in ("/", "/index.html"):
                return self._send_file(STATIC_DIR / "index.html")
            if path.startswith("/static/"):
                rel = path[len("/static/"):]
                target = (STATIC_DIR / rel).resolve()
                if str(target).startswith(str(STATIC_DIR.resolve())):
                    return self._send_file(target)
                return self._send_json({"error": "Forbidden"}, 403)

            if path == "/api/bootstrap":
                return self._send_json(
                    {
                        "settings": get_settings(),
                        "summary": get_sidebar_summary(),
                        "sources": list_sources(only_enabled=False),
                        "keywords": list_keyword_rules(),
                        "sync": _sync_status_dict(),
                    }
                )

            if path == "/api/sync/status":
                return self._send_json(
                    {
                        "sync": _sync_status_dict(),
                        "summary": get_sidebar_summary(),
                    }
                )

            if path == "/api/articles":
                tab = (qs.get("tab", ["hot"])[0] or "hot").strip()
                category = (qs.get("category", [""])[0] or "").strip() or None
                src_raw = (qs.get("source_id", [""])[0] or "").strip()
                source_id = int(src_raw) if src_raw.isdigit() else None
                search = (qs.get("search", [""])[0] or "").strip() or None
                unread_only = qs.get("unread_only", ["false"])[0].lower() == "true"
                dedupe = qs.get("dedupe", ["true"])[0].lower() == "true"
                limit = min(200, max(10, int(qs.get("limit", ["80"])[0] or 80)))
                offset = max(0, int(qs.get("offset", ["0"])[0] or 0))

                articles = query_articles(
                    tab=tab,
                    category=category,
                    source_id=source_id,
                    search=search,
                    unread_only=unread_only,
                    dedupe_clusters=dedupe,
                    limit=limit,
                    offset=offset,
                )
                return self._send_json({"articles": articles, "summary": get_sidebar_summary()})

            if path.startswith("/api/articles/"):
                tail = path[len("/api/articles/"):]
                if tail.isdigit():
                    art = get_article_by_id(int(tail))
                    if not art:
                        return self._send_json({"error": "Không tìm thấy bài viết"}, 404)
                    return self._send_json({"article": art})

            if path == "/api/sources":
                return self._send_json({"sources": list_sources(only_enabled=False)})

            if path == "/api/keywords":
                return self._send_json({"keywords": list_keyword_rules()})

            if path == "/api/digests":
                return self._send_json({"digests": list_digests(limit=12)})

            if path == "/api/settings":
                return self._send_json({"settings": get_settings()})

            return self._send_json({"error": "Endpoint not found"}, 404)
        except Exception as exc:
            return self._send_json({"error": str(exc)}, 500)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path

        try:
            body = self._read_json_body()

            if path == "/api/sync":
                sid = body.get("source_id")
                source_id = int(sid) if sid is not None else None
                scheduler.trigger_now(source_id=source_id)
                return self._send_json({"ok": True, "sync": _sync_status_dict()})

            if path == "/api/articles/mark-all-read":
                count = mark_all_read(
                    category=body.get("category") or None,
                    source_id=int(body["source_id"]) if body.get("source_id") else None,
                )
                return self._send_json({"ok": True, "marked": count, "summary": get_sidebar_summary()})

            if path.startswith("/api/articles/"):
                parts = path[len("/api/articles/"):].split("/")
                if len(parts) == 2 and parts[0].isdigit():
                    aid = int(parts[0])
                    action = parts[1]

                    if action == "state":
                        updated = mark_article_state(
                            aid,
                            is_read=body.get("is_read"),
                            is_saved=body.get("is_saved"),
                        )
                        return self._send_json({"article": updated, "summary": get_sidebar_summary()})

                    if action == "extract":
                        art = get_article_by_id(aid)
                        if not art:
                            return self._send_json({"error": "Không tìm thấy bài viết"}, 404)
                        try:
                            clean_html, og_img = async_worker.run_sync(
                                extract_clean_article(art["url"]), timeout=22.0
                            )
                        except Exception as exc:
                            return self._send_json(
                                {"ok": False, "error": format_network_error(exc), "article": art}, 200
                            )

                        if clean_html and len(strip_html_to_text(clean_html)) >= 120:
                            with get_conn() as conn:
                                conn.execute(
                                    """
                                    UPDATE articles
                                    SET clean_content = ?,
                                        thumbnail_url = CASE
                                            WHEN thumbnail_url = '' AND ? != '' THEN ?
                                            ELSE thumbnail_url
                                        END
                                    WHERE id = ?
                                    """,
                                    (clean_html, og_img, og_img, aid),
                                )
                        return self._send_json({"ok": True, "article": get_article_by_id(aid)})

                    if action == "summarize":
                        res = async_worker.run_sync(summarize_single_article(aid), timeout=40.0)
                        return self._send_json({"ok": True, **res, "article": get_article_by_id(aid)})

            if path == "/api/digests/generate":
                digest = async_worker.run_sync(generate_daily_digest(), timeout=45.0)
                return self._send_json({"ok": True, "digest": digest})

            if path == "/api/sources":
                name = (body.get("name") or "").strip()
                url = (body.get("url") or "").strip()
                if not name or not url:
                    return self._send_json({"error": "Vui lòng nhập tên và đường dẫn URL nguồn tin"}, 400)
                created = add_source(
                    name=name,
                    src_type=body.get("type") or "rss",
                    url=url,
                    category=body.get("category") or "Tổng hợp",
                    weight=float(body.get("weight") or 12.0),
                    selector=body.get("selector") or "",
                )
                scheduler.trigger_now(source_id=created["id"])
                return self._send_json({"ok": True, "source": created, "sources": list_sources()})

            if path.startswith("/api/sources/"):
                sid_str = path[len("/api/sources/"):]
                if sid_str.isdigit():
                    updated = update_source(int(sid_str), body)
                    return self._send_json({"ok": True, "source": updated, "sources": list_sources()})

            if path == "/api/keywords":
                kw = (body.get("keyword") or "").strip()
                if not kw:
                    return self._send_json({"error": "Vui lòng nhập từ khóa"}, 400)
                rule = add_keyword_rule(
                    keyword=kw,
                    action=body.get("action") or "boost",
                    score_delta=float(body.get("score_delta") or 10.0),
                )
                recompute_clusters_and_scores()
                return self._send_json({"ok": True, "rule": rule, "keywords": list_keyword_rules()})

            if path == "/api/settings":
                new_settings = update_settings(body)
                return self._send_json({"ok": True, "settings": new_settings})

            return self._send_json({"error": "Endpoint not found"}, 404)
        except Exception as exc:
            return self._send_json({"error": str(exc)}, 500)

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        try:
            if path.startswith("/api/sources/"):
                sid_str = path[len("/api/sources/"):]
                if sid_str.isdigit():
                    delete_source(int(sid_str))
                    return self._send_json(
                        {"ok": True, "sources": list_sources(), "summary": get_sidebar_summary()}
                    )
            if path.startswith("/api/keywords/"):
                kid_str = path[len("/api/keywords/"):]
                if kid_str.isdigit():
                    delete_keyword_rule(int(kid_str))
                    recompute_clusters_and_scores()
                    return self._send_json({"ok": True, "keywords": list_keyword_rules()})
            return self._send_json({"error": "Endpoint not found"}, 404)
        except Exception as exc:
            return self._send_json({"error": str(exc)}, 500)


def find_free_port(preferred: int = 18765) -> int:
    for port in (preferred, preferred + 1, preferred + 2, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    return preferred


def start_local_server(preferred_port: int = 18765, start_scheduler: bool = True) -> Tuple[ThreadingHTTPServer, int]:
    init_db()
    port = find_free_port(preferred_port)
    httpd = ThreadingHTTPServer(("127.0.0.1", port), HotNewsRequestHandler)
    server_thread = threading.Thread(target=httpd.serve_forever, name="HotNewsHTTPServer", daemon=True)
    server_thread.start()
    if start_scheduler:
        scheduler.start(initial_sync=True)
    return httpd, port
