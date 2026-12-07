import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from app.config import DB_PATH, DEFAULT_KEYWORD_RULES, DEFAULT_SETTINGS, DEFAULT_SOURCES


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def get_conn():
    conn = sqlite3.connect(str(DB_PATH), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                type TEXT NOT NULL DEFAULT 'rss',
                url TEXT NOT NULL UNIQUE,
                category TEXT NOT NULL DEFAULT 'Tổng hợp',
                weight REAL NOT NULL DEFAULT 10.0,
                enabled INTEGER NOT NULL DEFAULT 1,
                selector TEXT DEFAULT '',
                last_fetched_at TEXT,
                last_error TEXT DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS clusters (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                main_title TEXT NOT NULL,
                token_signature TEXT NOT NULL,
                source_count INTEGER NOT NULL DEFAULT 1,
                hot_score REAL NOT NULL DEFAULT 0.0,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS articles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
                cluster_id INTEGER REFERENCES clusters(id) ON DELETE SET NULL,
                title TEXT NOT NULL,
                url TEXT NOT NULL UNIQUE,
                summary TEXT DEFAULT '',
                ai_summary TEXT DEFAULT '',
                clean_content TEXT DEFAULT '',
                thumbnail_url TEXT DEFAULT '',
                engagement_score INTEGER NOT NULL DEFAULT 0,
                comments_count INTEGER NOT NULL DEFAULT 0,
                hot_score REAL NOT NULL DEFAULT 0.0,
                is_read INTEGER NOT NULL DEFAULT 0,
                is_saved INTEGER NOT NULL DEFAULT 0,
                is_notified INTEGER NOT NULL DEFAULT 0,
                is_muted INTEGER NOT NULL DEFAULT 0,
                published_at TEXT NOT NULL,
                fetched_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_articles_hot_score ON articles(hot_score DESC);
            CREATE INDEX IF NOT EXISTS idx_articles_published_at ON articles(published_at DESC);
            CREATE INDEX IF NOT EXISTS idx_articles_cluster_id ON articles(cluster_id);
            CREATE INDEX IF NOT EXISTS idx_articles_source_id ON articles(source_id);
            CREATE INDEX IF NOT EXISTS idx_articles_saved ON articles(is_saved);

            CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
                title,
                summary,
                clean_content,
                content='articles',
                content_rowid='id',
                tokenize='unicode61'
            );

            CREATE TRIGGER IF NOT EXISTS articles_ai AFTER INSERT ON articles BEGIN
                INSERT INTO articles_fts(rowid, title, summary, clean_content)
                VALUES (new.id, new.title, new.summary, new.clean_content);
            END;

            CREATE TRIGGER IF NOT EXISTS articles_ad AFTER DELETE ON articles BEGIN
                INSERT INTO articles_fts(articles_fts, rowid, title, summary, clean_content)
                VALUES ('delete', old.id, old.title, old.summary, old.clean_content);
            END;

            CREATE TRIGGER IF NOT EXISTS articles_au AFTER UPDATE OF title, summary, clean_content ON articles BEGIN
                INSERT INTO articles_fts(articles_fts, rowid, title, summary, clean_content)
                VALUES ('delete', old.id, old.title, old.summary, old.clean_content);
                INSERT INTO articles_fts(rowid, title, summary, clean_content)
                VALUES (new.id, new.title, new.summary, new.clean_content);
            END;

            CREATE TABLE IF NOT EXISTS keyword_rules (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                keyword TEXT NOT NULL UNIQUE,
                action TEXT NOT NULL DEFAULT 'boost',
                score_delta REAL NOT NULL DEFAULT 10.0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS digests (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                content TEXT NOT NULL,
                provider TEXT NOT NULL DEFAULT 'local',
                article_count INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            """
        )

        # Seed default settings
        for k, v in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)",
                (k, str(v)),
            )

        # Seed default sources if none exist
        src_count = conn.execute("SELECT COUNT(*) FROM sources").fetchone()[0]
        if src_count == 0:
            for src in DEFAULT_SOURCES:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO sources(name, type, url, category, weight, enabled)
                    VALUES (?, ?, ?, ?, ?, 1)
                    """,
                    (src["name"], src["type"], src["url"], src["category"], src["weight"]),
                )

        # Seed default keyword rules if none exist
        kw_count = conn.execute("SELECT COUNT(*) FROM keyword_rules").fetchone()[0]
        if kw_count == 0:
            ts = now_iso()
            for kw in DEFAULT_KEYWORD_RULES:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO keyword_rules(keyword, action, score_delta, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (kw["keyword"], kw["action"], kw["score_delta"], ts),
                )


def get_settings() -> Dict[str, str]:
    with get_conn() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        res = dict(DEFAULT_SETTINGS)
        for r in rows:
            res[r["key"]] = r["value"]
        return res


def update_settings(updates: Dict[str, Any]) -> Dict[str, str]:
    with get_conn() as conn:
        for k, v in updates.items():
            conn.execute(
                "INSERT INTO settings(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (k, str(v)),
            )
    return get_settings()


def list_sources(only_enabled: bool = False) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        sql = """
            SELECT s.*,
                   COUNT(a.id) AS article_count,
                   SUM(CASE WHEN a.is_read = 0 AND a.is_muted = 0 THEN 1 ELSE 0 END) AS unread_count
            FROM sources s
            LEFT JOIN articles a ON a.source_id = s.id
        """
        if only_enabled:
            sql += " WHERE s.enabled = 1"
        sql += " GROUP BY s.id ORDER BY s.category ASC, s.weight DESC, s.name ASC"
        rows = conn.execute(sql).fetchall()
        return [dict(r) for r in rows]


def add_source(name: str, src_type: str, url: str, category: str, weight: float = 12.0, selector: str = "") -> Dict[str, Any]:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO sources(name, type, url, category, weight, enabled, selector)
            VALUES (?, ?, ?, ?, ?, 1, ?)
            """,
            (name.strip(), src_type.strip(), url.strip(), category.strip() or "Tổng hợp", weight, selector.strip()),
        )
        row = conn.execute("SELECT * FROM sources WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def update_source(source_id: int, data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    allowed = {"name", "type", "url", "category", "weight", "enabled", "selector"}
    fields = {k: v for k, v in data.items() if k in allowed}
    if not fields:
        return None
    set_clause = ", ".join(f"{k} = ?" for k in fields)
    values = list(fields.values()) + [source_id]
    with get_conn() as conn:
        conn.execute(f"UPDATE sources SET {set_clause} WHERE id = ?", values)
        row = conn.execute("SELECT * FROM sources WHERE id = ?", (source_id,)).fetchone()
        return dict(row) if row else None


def delete_source(source_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
        return cur.rowcount > 0


def list_keyword_rules() -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM keyword_rules ORDER BY action ASC, score_delta DESC").fetchall()
        return [dict(r) for r in rows]


def add_keyword_rule(keyword: str, action: str, score_delta: float) -> Dict[str, Any]:
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO keyword_rules(keyword, action, score_delta, created_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(keyword) DO UPDATE SET action = excluded.action, score_delta = excluded.score_delta
            """,
            (keyword.strip(), action, score_delta, now_iso()),
        )
        row = conn.execute("SELECT * FROM keyword_rules WHERE keyword = ?", (keyword.strip(),)).fetchone()
        return dict(row)


def delete_keyword_rule(rule_id: int) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM keyword_rules WHERE id = ?", (rule_id,))
        return cur.rowcount > 0


def query_articles(
    tab: str = "hot",
    category: Optional[str] = None,
    source_id: Optional[int] = None,
    search: Optional[str] = None,
    unread_only: bool = False,
    dedupe_clusters: bool = False,
    limit: int = 80,
    offset: int = 0,
) -> List[Dict[str, Any]]:
    params: List[Any] = []
    where = ["a.is_muted = 0"]

    if tab == "saved":
        where.append("a.is_saved = 1")
    elif tab == "hot":
        where.append("a.hot_score >= 8.0")

    if unread_only:
        where.append("a.is_read = 0")

    if category:
        where.append("s.category = ?")
        params.append(category)

    if source_id:
        where.append("a.source_id = ?")
        params.append(source_id)

    fts_join = ""
    if search and search.strip():
        safe_tokens = [tok.replace('"', "") for tok in search.strip().split() if tok.strip()]
        if safe_tokens:
            fts_query = " AND ".join(f'"{tok}"*' for tok in safe_tokens)
            fts_join = "JOIN articles_fts fts ON fts.rowid = a.id"
            where.append("articles_fts MATCH ?")
            params.append(fts_query)

    where_sql = " AND ".join(where)

    if tab == "hot" and dedupe_clusters and not search:
        # Group by cluster so multi-source breaking news shows once at top with source_count badge
        sql = f"""
            SELECT a.id, a.source_id, a.cluster_id, a.title, a.url, a.summary, a.ai_summary,
                   a.thumbnail_url, a.engagement_score, a.comments_count,
                   MAX(a.hot_score) AS hot_score, a.is_read, a.is_saved,
                   a.published_at, a.fetched_at,
                   s.name AS source_name, s.category AS category, s.type AS source_type,
                   COALESCE(c.source_count, 1) AS cluster_source_count
            FROM articles a
            JOIN sources s ON s.id = a.source_id
            LEFT JOIN clusters c ON c.id = a.cluster_id
            {fts_join}
            WHERE {where_sql}
            GROUP BY COALESCE(a.cluster_id, -a.id)
            ORDER BY hot_score DESC, a.published_at DESC
            LIMIT ? OFFSET ?
        """
    else:
        order_sql = "a.hot_score DESC, a.published_at DESC" if tab == "hot" else "a.published_at DESC"
        sql = f"""
            SELECT a.id, a.source_id, a.cluster_id, a.title, a.url, a.summary, a.ai_summary,
                   a.thumbnail_url, a.engagement_score, a.comments_count,
                   a.hot_score, a.is_read, a.is_saved,
                   a.published_at, a.fetched_at,
                   s.name AS source_name, s.category AS category, s.type AS source_type,
                   COALESCE(c.source_count, 1) AS cluster_source_count
            FROM articles a
            JOIN sources s ON s.id = a.source_id
            LEFT JOIN clusters c ON c.id = a.cluster_id
            {fts_join}
            WHERE {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
        """

    params.extend([limit, offset])
    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]


def get_article_by_id(article_id: int) -> Optional[Dict[str, Any]]:
    with get_conn() as conn:
        row = conn.execute(
            """
            SELECT a.*, s.name AS source_name, s.category AS category, s.type AS source_type,
                   COALESCE(c.source_count, 1) AS cluster_source_count
            FROM articles a
            JOIN sources s ON s.id = a.source_id
            LEFT JOIN clusters c ON c.id = a.cluster_id
            WHERE a.id = ?
            """,
            (article_id,),
        ).fetchone()
        if not row:
            return None
        result = dict(row)

        # Attach related coverage from other sources in same cluster
        related = []
        if result.get("cluster_id"):
            rel_rows = conn.execute(
                """
                SELECT a.id, a.title, a.url, a.published_at, s.name AS source_name
                FROM articles a
                JOIN sources s ON s.id = a.source_id
                WHERE a.cluster_id = ? AND a.id != ?
                ORDER BY a.published_at DESC
                LIMIT 8
                """,
                (result["cluster_id"], article_id),
            ).fetchall()
            related = [dict(r) for r in rel_rows]
        result["related_articles"] = related
        return result


def mark_article_state(article_id: int, is_read: Optional[bool] = None, is_saved: Optional[bool] = None) -> Optional[Dict[str, Any]]:
    sets = []
    vals: List[Any] = []
    if is_read is not None:
        sets.append("is_read = ?")
        vals.append(1 if is_read else 0)
    if is_saved is not None:
        sets.append("is_saved = ?")
        vals.append(1 if is_saved else 0)
    if not sets:
        return get_article_by_id(article_id)
    vals.append(article_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE articles SET {', '.join(sets)} WHERE id = ?", vals)
    return get_article_by_id(article_id)


def mark_all_read(category: Optional[str] = None, source_id: Optional[int] = None) -> int:
    with get_conn() as conn:
        if source_id:
            cur = conn.execute("UPDATE articles SET is_read = 1 WHERE source_id = ? AND is_read = 0", (source_id,))
        elif category:
            cur = conn.execute(
                """
                UPDATE articles SET is_read = 1
                WHERE is_read = 0 AND source_id IN (SELECT id FROM sources WHERE category = ?)
                """,
                (category,),
            )
        else:
            cur = conn.execute("UPDATE articles SET is_read = 1 WHERE is_read = 0")
        return cur.rowcount


def get_sidebar_summary() -> Dict[str, Any]:
    with get_conn() as conn:
        totals = conn.execute(
            """
            SELECT
                COUNT(*) AS total_count,
                SUM(CASE WHEN is_read = 0 THEN 1 ELSE 0 END) AS unread_count,
                SUM(CASE WHEN is_saved = 1 THEN 1 ELSE 0 END) AS saved_count,
                SUM(CASE WHEN hot_score >= 25.0 THEN 1 ELSE 0 END) AS hot_count
            FROM articles
            WHERE is_muted = 0
            """
        ).fetchone()

        cat_rows = conn.execute(
            """
            SELECT s.category,
                   COUNT(a.id) AS total,
                   SUM(CASE WHEN a.is_read = 0 AND a.is_muted = 0 THEN 1 ELSE 0 END) AS unread
            FROM sources s
            LEFT JOIN articles a ON a.source_id = s.id
            WHERE s.enabled = 1
            GROUP BY s.category
            ORDER BY s.category ASC
            """
        ).fetchall()

        return {
            "total_count": totals["total_count"] or 0,
            "unread_count": totals["unread_count"] or 0,
            "saved_count": totals["saved_count"] or 0,
            "hot_count": totals["hot_count"] or 0,
            "categories": [dict(r) for r in cat_rows],
        }


def save_digest(title: str, content: str, provider: str, article_count: int) -> Dict[str, Any]:
    with get_conn() as conn:
        ts = now_iso()
        cur = conn.execute(
            "INSERT INTO digests(title, content, provider, article_count, created_at) VALUES (?, ?, ?, ?, ?)",
            (title, content, provider, article_count, ts),
        )
        row = conn.execute("SELECT * FROM digests WHERE id = ?", (cur.lastrowid,)).fetchone()
        return dict(row)


def list_digests(limit: int = 10) -> List[Dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM digests ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
