import math
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Set, Tuple

from app.database import get_conn, now_iso

STOPWORDS = {
    # Vietnamese common stopwords
    "va", "cua", "la", "co", "trong", "cho", "duoc", "voi", "nhung", "cac",
    "mot", "nay", "khi", "tu", "den", "ve", "tren", "theo", "sau", "truoc",
    "nguoi", "nam", "ngay", "gio", "tai", "se", "da", "dang", "rat", "nhieu",
    "hon", "nhat", "khong", "chua", "cung", "nhu", "vi", "do", "de", "ra",
    "vao", "len", "xuong", "qua", "lai", "con", "moi", "tin", "bai", "bao",
    # English common stopwords
    "the", "and", "for", "that", "with", "this", "from", "are", "was", "were",
    "have", "has", "had", "not", "but", "what", "all", "can", "out", "new",
    "how", "why", "who", "its", "into", "about", "after", "over", "more", "will",
}


def strip_accents(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def tokenize_title(title: str) -> Set[str]:
    # Remove trailing source suffix like " - VnExpress" or " | TechCrunch"
    cleaned = re.split(r"\s+[-|–—]\s+(?=[^-|–—]{2,30}$)", title)[0]
    ascii_text = strip_accents(cleaned.lower())
    words = re.findall(r"[a-z0-9]{2,}", ascii_text)
    tokens = {w for w in words if w not in STOPWORDS and not w.isdigit()}
    return tokens


def jaccard_similarity(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    if inter < 2:
        return 0.0
    union = len(a | b)
    return inter / union if union else 0.0


def parse_iso_dt(dt_str: str) -> datetime:
    try:
        dt = datetime.fromisoformat(dt_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return datetime.now(timezone.utc)


def compute_article_hot_score(
    source_weight: float,
    cluster_source_count: int,
    engagement_score: int,
    comments_count: int,
    keyword_bonus: float,
    published_at_str: str,
    now_dt: datetime,
) -> float:
    pub_dt = parse_iso_dt(published_at_str)
    age_hours = max(0.0, (now_dt - pub_dt).total_seconds() / 3600.0)

    # Cross-source coverage bonus: jumps strongly when 2, 3, 4+ distinct sources cover same story
    w_cluster = max(0, cluster_source_count - 1) * 18.0

    # Social engagement logarithmic bonus (HackerNews points, Reddit upvotes, comments)
    raw_eng = max(0, engagement_score) + max(0, comments_count) * 2
    w_engagement = math.log10(raw_eng + 1) * 14.0 if raw_eng > 0 else 0.0

    numerator = max(1.0, source_weight + w_cluster + w_engagement + keyword_bonus)
    decay = math.pow((age_hours / 3.0) + 1.5, 1.35)
    score = (numerator / decay) * 3.2
    return round(min(99.9, max(0.1, score)), 1)


def recompute_clusters_and_scores() -> Dict[str, int]:
    """
    1. Evaluate keyword rules (boost / mute) across recent articles.
    2. Group recent articles (last 48h) into event clusters across distinct sources.
    3. Recompute time-decayed hot_score for all recent articles.
    """
    now_dt = datetime.now(timezone.utc)
    cutoff_48h = (now_dt - timedelta(hours=48)).isoformat()
    cutoff_7d = (now_dt - timedelta(days=7)).isoformat()

    with get_conn() as conn:
        rules = conn.execute("SELECT keyword, action, score_delta FROM keyword_rules").fetchall()
        recent_rows = conn.execute(
            """
            SELECT a.id, a.source_id, a.title, a.summary, a.engagement_score,
                   a.comments_count, a.published_at, s.weight AS source_weight
            FROM articles a
            JOIN sources s ON s.id = a.source_id
            WHERE a.published_at >= ?
            ORDER BY a.published_at DESC
            """,
            (cutoff_7d,),
        ).fetchall()

        if not recent_rows:
            return {"clustered": 0, "scored": 0}

        # Step 1: Build clusters among articles from last 48 hours
        clusters_mem: List[Dict] = []
        article_to_cluster_idx: Dict[int, int] = {}

        for r in recent_rows:
            if r["published_at"] < cutoff_48h:
                continue
            tokens = tokenize_title(r["title"])
            if len(tokens) < 3:
                continue

            best_idx = -1
            best_sim = 0.0
            for idx, cl in enumerate(clusters_mem):
                sim = jaccard_similarity(tokens, cl["tokens"])
                if sim >= 0.42 and sim > best_sim:
                    best_sim = sim
                    best_idx = idx

            if best_idx >= 0:
                cl = clusters_mem[best_idx]
                cl["article_ids"].append(r["id"])
                cl["source_ids"].add(r["source_id"])
                # Keep core tokens stable
                if len(cl["tokens"]) < 14:
                    cl["tokens"] = cl["tokens"] | tokens
                article_to_cluster_idx[r["id"]] = best_idx
            else:
                new_idx = len(clusters_mem)
                clusters_mem.append(
                    {
                        "main_title": r["title"],
                        "tokens": tokens,
                        "article_ids": [r["id"]],
                        "source_ids": {r["source_id"]},
                    }
                )
                article_to_cluster_idx[r["id"]] = new_idx

        # Persist multi-article clusters
        conn.execute("UPDATE articles SET cluster_id = NULL WHERE published_at >= ?", (cutoff_48h,))
        conn.execute("DELETE FROM clusters")

        ts = now_iso()
        idx_to_db_cluster: Dict[int, Tuple[int, int]] = {}
        multi_clusters = 0

        for idx, cl in enumerate(clusters_mem):
            src_count = len(cl["source_ids"])
            if len(cl["article_ids"]) >= 2 and src_count >= 2:
                multi_clusters += 1
                sig = " ".join(sorted(list(cl["tokens"]))[:12])
                cur = conn.execute(
                    """
                    INSERT INTO clusters(main_title, token_signature, source_count, hot_score, updated_at)
                    VALUES (?, ?, ?, 0, ?)
                    """,
                    (cl["main_title"], sig, src_count, ts),
                )
                db_cid = cur.lastrowid
                idx_to_db_cluster[idx] = (db_cid, src_count)

        # Step 2: Score every article & apply keyword rules
        updates = []
        cluster_max_score: Dict[int, float] = {}

        for r in recent_rows:
            aid = r["id"]
            text_lower = f"{r['title']} {r['summary'] or ''}".lower()
            is_muted = 0
            kw_bonus = 0.0

            for rule in rules:
                kw = rule["keyword"].lower()
                if kw and kw in text_lower:
                    if rule["action"] == "mute":
                        is_muted = 1
                    elif rule["action"] in ("boost", "notify"):
                        kw_bonus += float(rule["score_delta"])

            c_idx = article_to_cluster_idx.get(aid, -1)
            db_cid = None
            src_count = 1
            if c_idx in idx_to_db_cluster:
                db_cid, src_count = idx_to_db_cluster[c_idx]

            score = compute_article_hot_score(
                source_weight=float(r["source_weight"] or 10.0),
                cluster_source_count=src_count,
                engagement_score=int(r["engagement_score"] or 0),
                comments_count=int(r["comments_count"] or 0),
                keyword_bonus=kw_bonus,
                published_at_str=r["published_at"],
                now_dt=now_dt,
            )

            if db_cid is not None:
                cluster_max_score[db_cid] = max(cluster_max_score.get(db_cid, 0.0), score)

            updates.append((db_cid, score, is_muted, aid))

        conn.executemany(
            "UPDATE articles SET cluster_id = ?, hot_score = ?, is_muted = ? WHERE id = ?",
            updates,
        )

        for db_cid, max_sc in cluster_max_score.items():
            conn.execute("UPDATE clusters SET hot_score = ? WHERE id = ?", (max_sc, db_cid))

        # Decay older articles (>7 days) gently
        conn.execute(
            "UPDATE articles SET hot_score = ROUND(hot_score * 0.5, 1) WHERE published_at < ? AND hot_score > 1.0",
            (cutoff_7d,),
        )

        return {"clustered": multi_clusters, "scored": len(updates)}
