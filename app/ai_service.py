import re
from datetime import datetime
from typing import Any, Dict, List, Tuple

from app.database import (
    get_article_by_id,
    get_conn,
    get_settings,
    query_articles,
    save_digest,
)
from app.extractor import extract_clean_article, strip_html_to_text
from app.hotness import tokenize_title
from app.http_client import create_async_client


def _extractive_bullet_summary(title: str, plain_text: str, max_bullets: int = 4) -> str:
    """
    Fast local extractive summarizer (works offline without any API key).
    Ranks sentences by title keyword overlap, position, and length quality.
    """
    if not plain_text or len(plain_text.strip()) < 60:
        return f"• {title}"

    raw_sentences = re.split(r"(?<=[.!?…])\s+", plain_text.strip())
    sentences: List[str] = []
    for s in raw_sentences:
        s_clean = s.strip()
        if 35 <= len(s_clean) <= 340 and s_clean not in sentences:
            sentences.append(s_clean)

    if not sentences:
        snippet = plain_text.strip()[:300]
        return f"• {snippet}"

    title_tokens = tokenize_title(title)
    scored: List[Tuple[float, int, str]] = []
    for idx, sent in enumerate(sentences[:30]):
        sent_tokens = tokenize_title(sent)
        overlap = len(title_tokens & sent_tokens)
        pos_bonus = 2.5 if idx == 0 else (1.5 if idx <= 2 else max(0.2, 1.0 - idx * 0.04))
        num_bonus = 0.8 if re.search(r"\d+", sent) else 0.0
        score = overlap * 2.2 + pos_bonus + num_bonus
        scored.append((score, idx, sent))

    scored.sort(key=lambda x: x[0], reverse=True)
    chosen = sorted(scored[:max_bullets], key=lambda x: x[1])
    return "\n".join(f"• {item[2]}" for item in chosen)


async def _call_llm(prompt: str, settings: Dict[str, str]) -> Tuple[str, str]:
    provider = (settings.get("ai_provider") or "gemini").strip().lower()
    api_key = (settings.get("ai_api_key") or "").strip()
    model = (settings.get("ai_model") or "").strip()
    base_url = (settings.get("ai_base_url") or "http://localhost:11434/v1").strip().rstrip("/")

    if provider == "gemini":
        if not api_key:
            return "", ""
        model_name = model or "gemini-2.5-flash"
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={api_key}"
        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.3, "maxOutputTokens": 900},
        }
        async with create_async_client(timeout=30.0) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            data = resp.json()
            candidates = data.get("candidates") or []
            if candidates:
                parts = candidates[0].get("content", {}).get("parts", [])
                text = "".join(p.get("text", "") for p in parts).strip()
                if text:
                    return text, f"Gemini ({model_name})"

    elif provider in ("openai", "ollama"):
        if provider == "openai" and not api_key:
            return "", ""
        endpoint = (base_url or "https://api.openai.com/v1") + "/chat/completions"
        model_name = model or ("llama3.2" if provider == "ollama" else "gpt-4o-mini")
        headers = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        payload = {
            "model": model_name,
            "messages": [
                {
                    "role": "system",
                    "content": "Bạn là biên tập viên tin tức chuyên nghiệp. Trả lời ngắn gọn, súc tích bằng tiếng Việt.",
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.3,
        }
        async with create_async_client(timeout=35.0, extra_headers=headers) as client:
            resp = await client.post(endpoint, json=payload)
            resp.raise_for_status()
            data = resp.json()
            choices = data.get("choices") or []
            if choices:
                text = (choices[0].get("message", {}).get("content") or "").strip()
                if text:
                    label = "Ollama" if provider == "ollama" else "OpenAI"
                    return text, f"{label} ({model_name})"

    return "", ""


async def summarize_single_article(article_id: int) -> Dict[str, Any]:
    article = get_article_by_id(article_id)
    if not article:
        raise ValueError("Không tìm thấy bài viết")

    clean_html = article.get("clean_content") or ""
    if len(strip_html_to_text(clean_html)) < 220:
        try:
            extracted_html, og_img = await extract_clean_article(article["url"])
            if extracted_html:
                clean_html = extracted_html
                with get_conn() as conn:
                    conn.execute(
                        """
                        UPDATE articles
                        SET clean_content = ?,
                            thumbnail_url = CASE WHEN thumbnail_url = '' AND ? != '' THEN ? ELSE thumbnail_url END
                        WHERE id = ?
                        """,
                        (clean_html, og_img, og_img, article_id),
                    )
        except Exception:
            pass

    body_text = strip_html_to_text(clean_html) or article.get("summary") or ""
    settings = get_settings()

    prompt = (
        "Hãy tóm tắt bài báo dưới đây thành 3 đến 4 gạch đầu dòng (bắt đầu bằng ký tự •) thật ngắn gọn, "
        "nêu bật con số/sự kiện cốt lõi bằng tiếng Việt:\n\n"
        f"Tiêu đề: {article['title']}\n"
        f"Nguồn: {article.get('source_name', '')}\n"
        f"Nội dung:\n{body_text[:5500]}"
    )

    ai_text = ""
    provider_used = "Tóm tắt trích xuất cục bộ"
    try:
        ai_text, llm_label = await _call_llm(prompt, settings)
        if ai_text:
            provider_used = llm_label
    except Exception:
        ai_text = ""

    if not ai_text:
        ai_text = _extractive_bullet_summary(article["title"], body_text, max_bullets=4)

    with get_conn() as conn:
        conn.execute("UPDATE articles SET ai_summary = ? WHERE id = ?", (ai_text, article_id))

    return {
        "article_id": article_id,
        "ai_summary": ai_text,
        "provider": provider_used,
    }


async def generate_daily_digest() -> Dict[str, Any]:
    top_articles = query_articles(tab="hot", dedupe_clusters=True, limit=12)
    if not top_articles:
        top_articles = query_articles(tab="latest", limit=12)

    if not top_articles:
        raise ValueError("Chưa có dữ liệu bài viết để tổng hợp bản tin. Hãy nhấn 'Cập nhật' trước.")

    now_label = datetime.now().strftime("%H:%M - %d/%m/%Y")
    title = f"Bản Tin Nóng Tổng Hợp ({now_label})"
    settings = get_settings()

    lines_for_prompt = []
    for idx, art in enumerate(top_articles, start=1):
        src_badge = (
            f"{art['cluster_source_count']} nguồn đưa tin"
            if art.get("cluster_source_count", 1) > 1
            else art.get("source_name", "")
        )
        lines_for_prompt.append(
            f"{idx}. [{art.get('category', 'Tin tức')} | {src_badge} | {art.get('hot_score', 0)}đ] "
            f"{art['title']} — {art.get('summary', '')[:220]}"
        )

    prompt = (
        "Dựa trên danh sách các tin nóng nhất trong ngày dưới đây, hãy biên tập một 'Bản Tin Tổng Hợp Nhanh' "
        "bằng tiếng Việt, chia theo nhóm chủ đề rõ ràng, súc tích, dễ đọc trong 2 phút:\n\n"
        + "\n".join(lines_for_prompt)
    )

    content = ""
    provider_used = "Tổng hợp thông minh cục bộ"
    try:
        ai_text, llm_label = await _call_llm(prompt, settings)
        if ai_text:
            content = ai_text
            provider_used = llm_label
    except Exception:
        content = ""

    if not content:
        # Structured local digest grouped by category
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for art in top_articles:
            cat = art.get("category") or "Tổng hợp"
            grouped.setdefault(cat, []).append(art)

        sections: List[str] = []
        for cat, items in grouped.items():
            sec_lines = [f"### 📌 {cat}"]
            for a in items:
                multi = f" *(🔥 {a['cluster_source_count']} báo đưa tin)*" if a.get("cluster_source_count", 1) > 1 else ""
                desc = f" — {a['summary'][:160]}" if a.get("summary") else ""
                sec_lines.append(f"• **{a['title']}** ({a['source_name']}, {a['hot_score']}đ){multi}{desc}")
            sections.append("\n".join(sec_lines))
        content = "\n\n".join(sections)

    saved = save_digest(
        title=title,
        content=content,
        provider=provider_used,
        article_count=len(top_articles),
    )
    return saved
