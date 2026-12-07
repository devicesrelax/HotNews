import asyncio
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

import httpx

from app.database import get_conn, get_settings, list_sources, now_iso
from app.extractor import (
    extract_article_links_from_page,
    extract_first_image,
    sanitize_reader_html,
    strip_html_to_text,
)
from app.hotness import recompute_clusters_and_scores
from app.http_client import create_async_client, format_network_error
from app.rss_parser import parse_feed_xml


async def fetch_rss_source(client: httpx.AsyncClient, source: Dict[str, Any], max_items: int) -> List[Dict[str, Any]]:
    resp = await client.get(source["url"])
    resp.raise_for_status()
    entries = parse_feed_xml(resp.content)
    items: List[Dict[str, Any]] = []

    for entry in entries[:max_items]:
        title = strip_html_to_text(entry.get("title", ""))
        link = (entry.get("link") or "").strip()
        if not title or not link:
            continue

        raw_desc = entry.get("description") or ""
        summary_txt = strip_html_to_text(raw_desc)
        if len(summary_txt) > 360:
            summary_txt = summary_txt[:357] + "..."

        thumb = entry.get("thumbnail") or extract_first_image(raw_desc, base_url=link)
        content_raw = entry.get("content_html") or raw_desc
        clean_inline = sanitize_reader_html(content_raw, base_url=link) if len(strip_html_to_text(content_raw)) > 480 else ""

        items.append(
            {
                "source_id": source["id"],
                "title": title,
                "url": link,
                "summary": summary_txt,
                "clean_content": clean_inline,
                "thumbnail_url": thumb,
                "engagement_score": 0,
                "comments_count": 0,
                "published_at": entry.get("published_at") or now_iso(),
            }
        )
    return items


async def fetch_hackernews_source(client: httpx.AsyncClient, source: Dict[str, Any], max_items: int) -> List[Dict[str, Any]]:
    resp = await client.get(source["url"])
    resp.raise_for_status()
    story_ids = (resp.json() or [])[: min(max_items, 25)]

    sem = asyncio.Semaphore(8)

    async def get_item(sid: int) -> Optional[Dict[str, Any]]:
        async with sem:
            try:
                r = await client.get(f"https://hacker-news.firebaseio.com/v0/item/{sid}.json")
                if r.status_code != 200:
                    return None
                data = r.json()
                if not data or data.get("type") != "story" or not data.get("title"):
                    return None
                hn_url = f"https://news.ycombinator.com/item?id={sid}"
                url = data.get("url") or hn_url
                ts = data.get("time")
                pub_iso = (
                    datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
                    if ts
                    else now_iso()
                )
                score = int(data.get("score") or 0)
                comments = int(data.get("descendants") or 0)
                text_body = strip_html_to_text(data.get("text") or "")
                summary = (
                    text_body[:320]
                    if text_body
                    else f"Thảo luận nổi bật trên Hacker News ({score} points • {comments} bình luận)."
                )
                return {
                    "source_id": source["id"],
                    "title": data["title"].strip(),
                    "url": url,
                    "summary": summary,
                    "clean_content": sanitize_reader_html(data.get("text") or "", base_url=hn_url),
                    "thumbnail_url": "",
                    "engagement_score": score,
                    "comments_count": comments,
                    "published_at": pub_iso,
                }
            except Exception:
                return None

    fetched = await asyncio.gather(*(get_item(sid) for sid in story_ids))
    return [x for x in fetched if x is not None]


async def fetch_reddit_source(client: httpx.AsyncClient, source: Dict[str, Any], max_items: int) -> List[Dict[str, Any]]:
    url = source["url"]
    headers = {"User-Agent": "windows:HotNewsDesktop:v1.0 (by /u/hotnews_reader)"}
    resp = await client.get(url, headers=headers)
    if resp.status_code != 200:
        base_no_query = url.split("?")[0]
        rss_url = base_no_query.split(".json")[0].rstrip("/") + "/.rss"
        rss_src = dict(source)
        rss_src["url"] = rss_url
        return await fetch_rss_source(client, rss_src, max_items)

    payload = resp.json()
    children = payload.get("data", {}).get("children", [])
    items: List[Dict[str, Any]] = []
    for child in children[:max_items]:
        d = child.get("data", {})
        if d.get("stickied"):
            continue
        title = (d.get("title") or "").strip()
        permalink = "https://www.reddit.com" + d.get("permalink", "")
        target_url = d.get("url_overridden_by_dest") or d.get("url") or permalink
        if not title:
            continue
        created = d.get("created_utc")
        pub_iso = datetime.fromtimestamp(created, tz=timezone.utc).isoformat() if created else now_iso()
        selftext = strip_html_to_text(d.get("selftext") or "")
        ups = int(d.get("ups") or d.get("score") or 0)
        comments = int(d.get("num_comments") or 0)
        summary = selftext[:350] if selftext else f"Bài thảo luận Reddit ({ups} upvotes • {comments} bình luận)."

        thumb = d.get("thumbnail") or ""
        if not thumb.startswith("http"):
            thumb = ""

        items.append(
            {
                "source_id": source["id"],
                "title": title,
                "url": target_url,
                "summary": summary,
                "clean_content": "",
                "thumbnail_url": thumb,
                "engagement_score": ups,
                "comments_count": comments,
                "published_at": pub_iso,
            }
        )
    return items


async def fetch_scraper_source(client: httpx.AsyncClient, source: Dict[str, Any], max_items: int) -> List[Dict[str, Any]]:
    resp = await client.get(source["url"])
    resp.raise_for_status()
    base_url = str(resp.url)
    hint = (source.get("selector") or "").strip()
    pairs = extract_article_links_from_page(resp.text, base_url=base_url, keyword_hint=hint)
    ts = now_iso()

    items: List[Dict[str, Any]] = []
    for title, full_url in pairs[:max_items]:
        items.append(
            {
                "source_id": source["id"],
                "title": title,
                "url": full_url,
                "summary": "",
                "clean_content": "",
                "thumbnail_url": "",
                "engagement_score": 0,
                "comments_count": 0,
                "published_at": ts,
            }
        )
    return items


async def _collect_one_source(
    client: httpx.AsyncClient,
    sem: asyncio.Semaphore,
    source: Dict[str, Any],
    max_items: int,
) -> Dict[str, Any]:
    async with sem:
        stype = (source.get("type") or "rss").lower()
        try:
            if stype == "hackernews":
                items = await fetch_hackernews_source(client, source, max_items)
            elif stype == "reddit":
                items = await fetch_reddit_source(client, source, max_items)
            elif stype == "scraper":
                items = await fetch_scraper_source(client, source, max_items)
            else:
                items = await fetch_rss_source(client, source, max_items)
            return {"source_id": source["id"], "items": items, "error": ""}
        except Exception as exc:
            return {"source_id": source["id"], "items": [], "error": format_network_error(exc)}


class SyncStatus:
    is_syncing: bool = False
    last_sync_at: Optional[str] = None
    last_new_count: int = 0
    error_count: int = 0
    proxy_auth_needed: bool = False
    progress_text: str = "Sẵn sàng"


sync_state = SyncStatus()
_hot_alert_callback: Optional[Callable[[str, str], None]] = None


def set_hot_alert_callback(cb: Callable[[str, str], None]) -> None:
    global _hot_alert_callback
    _hot_alert_callback = cb


async def collect_all_sources(source_id: Optional[int] = None) -> Dict[str, Any]:
    if sync_state.is_syncing:
        return {"status": "busy", "new_articles": 0}

    sync_state.is_syncing = True
    sync_state.progress_text = "Đang thu thập tin tức từ các nguồn..."
    try:
        settings = get_settings()
        max_items = int(settings.get("max_articles_per_source", "25") or 25)

        sources = list_sources(only_enabled=True)
        if source_id is not None:
            sources = [s for s in sources if s["id"] == source_id]

        if not sources:
            sync_state.progress_text = "Chưa có nguồn tin nào được bật"
            return {"status": "ok", "new_articles": 0, "sources_checked": 0}

        sem = asyncio.Semaphore(6)
        async with create_async_client(timeout=14.0) as client:
            tasks = [_collect_one_source(client, sem, src, max_items) for src in sources]
            results = await asyncio.gather(*tasks)

        sync_state.progress_text = "Đang phân tích trùng lặp & tính điểm Hot..."
        fetched_ts = now_iso()
        err_count = 0
        proxy_407 = False

        with get_conn() as conn:
            before_count = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]

            for res in results:
                sid = res["source_id"]
                err = res["error"]
                if err:
                    err_count += 1
                    if "407" in err:
                        proxy_407 = True
                conn.execute(
                    "UPDATE sources SET last_fetched_at = ?, last_error = ? WHERE id = ?",
                    (fetched_ts, err, sid),
                )
                for item in res["items"]:
                    conn.execute(
                        """
                        INSERT INTO articles(
                            source_id, title, url, summary, clean_content, thumbnail_url,
                            engagement_score, comments_count, published_at, fetched_at
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(url) DO UPDATE SET
                            engagement_score = MAX(articles.engagement_score, excluded.engagement_score),
                            comments_count = MAX(articles.comments_count, excluded.comments_count),
                            thumbnail_url = CASE
                                WHEN articles.thumbnail_url = '' THEN excluded.thumbnail_url
                                ELSE articles.thumbnail_url
                            END
                        """,
                        (
                            item["source_id"],
                            item["title"],
                            item["url"],
                            item["summary"],
                            item["clean_content"],
                            item["thumbnail_url"],
                            item["engagement_score"],
                            item["comments_count"],
                            item["published_at"],
                            fetched_ts,
                        ),
                    )

            after_count = conn.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
            new_count = max(0, after_count - before_count)

        score_stats = recompute_clusters_and_scores()

        # Check if any newly fetched breaking news should trigger Windows Toast Notification
        if new_count > 0 and settings.get("enable_notifications", "true") == "true" and _hot_alert_callback:
            threshold = float(settings.get("notification_threshold", "75") or 75.0)
            with get_conn() as conn:
                top_unnotified = conn.execute(
                    """
                    SELECT a.id, a.title, a.hot_score, s.name AS source_name,
                           COALESCE(c.source_count, 1) AS src_cnt
                    FROM articles a
                    JOIN sources s ON s.id = a.source_id
                    LEFT JOIN clusters c ON c.id = a.cluster_id
                    WHERE a.is_notified = 0 AND a.is_muted = 0 AND a.hot_score >= ?
                    ORDER BY a.hot_score DESC
                    LIMIT 1
                    """,
                    (threshold,),
                ).fetchone()
                if top_unnotified:
                    conn.execute("UPDATE articles SET is_notified = 1 WHERE hot_score >= ?", (threshold,))
                    badge = (
                        f"{top_unnotified['src_cnt']} báo cùng đưa tin"
                        if top_unnotified["src_cnt"] > 1
                        else top_unnotified["source_name"]
                    )
                    _hot_alert_callback(
                        f"🔥 Tin Nóng ({top_unnotified['hot_score']}đ • {badge})",
                        top_unnotified["title"],
                    )

        sync_state.last_sync_at = fetched_ts
        sync_state.last_new_count = new_count
        sync_state.error_count = err_count
        sync_state.proxy_auth_needed = proxy_407
        if proxy_407:
            sync_state.progress_text = "Cần cấu hình tài khoản Proxy trong Cài đặt (Lỗi 407)"
        elif err_count == len(sources) and new_count == 0:
            sync_state.progress_text = "Không kết nối được nguồn tin (kiểm tra mạng/Proxy)"
        else:
            sync_state.progress_text = f"Đã cập nhật (+{new_count} tin mới)"

        return {
            "status": "ok",
            "new_articles": new_count,
            "sources_checked": len(sources),
            "errors": err_count,
            "proxy_auth_needed": proxy_407,
            "clusters": score_stats["clustered"],
        }
    finally:
        sync_state.is_syncing = False
