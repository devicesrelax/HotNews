import asyncio
import httpx
import pytest

from app import config, database
from app.ai_service import generate_daily_digest, summarize_single_article
from app.extractor import _DomBuilder, _find_best_article_node, _render_clean_node, strip_html_to_text
from app.hotness import recompute_clusters_and_scores
from app.rss_parser import parse_feed_xml
from app.server import start_local_server


@pytest.fixture()
def temp_db(tmp_path, monkeypatch):
    test_db = tmp_path / "test_hotnews.db"
    monkeypatch.setattr(config, "DB_PATH", test_db)
    monkeypatch.setattr(database, "DB_PATH", test_db)
    database.init_db()
    return test_db


def test_rss_and_atom_parser():
    rss_sample = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <title>VnExpress Tin Noi Bat</title>
        <item>
          <title><![CDATA[Việt Nam đẩy mạnh phát triển công nghệ bán dẫn và AI]]></title>
          <description><![CDATA[<a href="https://vnexpress.net/a.html"><img src="https://img.vn/thumb1.jpg"/></a> Nhiều tập đoàn công nghệ đầu tư trung tâm R&D mới.]]></description>
          <pubDate>Mon, 07 Dec 2026 07:30:00 +0700</pubDate>
          <link>https://vnexpress.net/ban-dan-ai-1.html</link>
        </item>
      </channel>
    </rss>
    """.encode("utf-8")
    entries = parse_feed_xml(rss_sample)
    assert len(entries) == 1
    assert "bán dẫn và AI" in entries[0]["title"]
    assert entries[0]["link"] == "https://vnexpress.net/ban-dan-ai-1.html"
    assert "Nhiều tập đoàn" in strip_html_to_text(entries[0]["description"])


def test_clean_reader_extraction():
    raw_page = """
    <html>
      <head><meta property="og:image" content="https://example.com/hero.jpg" /></head>
      <body>
        <nav><a href="/">Trang chủ</a><a href="/ads">Quảng cáo</a></nav>
        <article class="fck_detail">
          <p>Ngành công nghiệp trí tuệ nhân tạo và bán dẫn đang chứng kiến tốc độ tăng trưởng vượt bậc trong năm 2026 với hàng loạt trung tâm nghiên cứu mới.</p>
          <p>Các chuyên gia nhận định nguồn nhân lực kỹ sư phần mềm tại Việt Nam đóng vai trò then chốt trong chuỗi cung ứng toàn cầu hiện nay.</p>
          <div class="box-tinlienquan"><a href="/old">Tin liên quan rác</a></div>
          <script>alert('ads');</script>
          <img data-src="/images/chart.png" alt="Biểu đồ" />
        </article>
        <footer>Bản quyền</footer>
      </body>
    </html>
    """
    builder = _DomBuilder()
    builder.feed(raw_page)
    assert builder.og_image == "https://example.com/hero.jpg"
    best = _find_best_article_node(builder.root)
    assert best is not None
    clean_html = _render_clean_node(best, base_url="https://example.com/post/1")
    assert "trí tuệ nhân tạo" in clean_html
    assert "alert" not in clean_html
    assert "Tin liên quan rác" not in clean_html
    assert 'src="https://example.com/images/chart.png"' in clean_html


def test_clustering_hotness_and_fts_search(temp_db):
    sources = database.list_sources()
    assert len(sources) >= 5
    s1, s2, s3 = sources[0]["id"], sources[1]["id"], sources[2]["id"]
    ts = database.now_iso()

    with database.get_conn() as conn:
        # Three distinct sources reporting the same breaking event -> should cluster & rank #1 Hot
        conn.execute(
            """
            INSERT INTO articles(source_id, title, url, summary, clean_content, published_at, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                s1,
                "Ngân hàng Nhà nước công bố giảm lãi suất điều hành hỗ trợ doanh nghiệp",
                "https://b1.vn/lai-suat-1",
                "Quyết định giảm lãi suất điều hành có hiệu lực từ tuần tới nhằm thúc đẩy tín dụng.",
                "<p>Ngân hàng Nhà nước chính thức điều chỉnh giảm 0.5% lãi suất điều hành từ đầu tuần tới. Động thái này giúp giảm chi phí vốn vay cho các doanh nghiệp sản xuất và xuất khẩu trên cả nước.</p>",
                ts,
                ts,
            ),
        )
        conn.execute(
            """
            INSERT INTO articles(source_id, title, url, summary, clean_content, published_at, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                s2,
                "Giảm lãi suất điều hành hỗ trợ doanh nghiệp: Ngân hàng Nhà nước thông báo mới",
                "https://b2.vn/lai-suat-2",
                "Mặt bằng lãi suất cho vay dự kiến hạ nhiệt mạnh sau quyết định mới.",
                "<p>Chi tiết thông tư điều chỉnh lãi suất điều hành vừa được công bố sáng nay.</p>",
                ts,
                ts,
            ),
        )
        conn.execute(
            """
            INSERT INTO articles(source_id, title, url, summary, clean_content, published_at, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                s3,
                "Ra mắt kiến trúc chip bán dẫn thế hệ mới tiết kiệm 40% điện năng",
                "https://b3.vn/chip-moi",
                "Chip mới tối ưu cho máy trạm AI cá nhân.",
                "<p>Dòng vi xử lý bán dẫn tiến trình 2nm mới giúp tăng gấp đôi hiệu năng tính toán mô hình ngôn ngữ lớn trên máy tính Windows cá nhân.</p>",
                ts,
                ts,
            ),
        )

    stats = recompute_clusters_and_scores()
    assert stats["clustered"] >= 1
    assert stats["scored"] == 3

    hot_deduped = database.query_articles(tab="hot", dedupe_clusters=True)
    assert len(hot_deduped) == 2  # 3 articles deduplicated into 2 stories!
    assert hot_deduped[0]["cluster_source_count"] == 2
    assert "lãi suất" in hot_deduped[0]["title"].lower()

    # Verify FTS5 full-text search
    search_hits = database.query_articles(tab="latest", search="2nm")
    assert len(search_hits) == 1
    assert "bán dẫn" in search_hits[0]["title"]

    # Verify AI / Local Summarization & Daily Digest
    sum_res = asyncio.run(summarize_single_article(hot_deduped[0]["id"]))
    assert "•" in sum_res["ai_summary"]

    digest = asyncio.run(generate_daily_digest())
    assert digest["article_count"] >= 2
    assert "lãi suất" in digest["content"].lower()


def test_http_server_endpoints(temp_db):
    httpd, port = start_local_server(preferred_port=0, start_scheduler=False)
    base = f"http://127.0.0.1:{port}"
    try:
        r_html = httpx.get(f"{base}/", trust_env=False)
        assert r_html.status_code == 200
        assert "HotNews" in r_html.text

        r_boot = httpx.get(f"{base}/api/bootstrap", trust_env=False)
        assert r_boot.status_code == 200
        boot = r_boot.json()
        assert "settings" in boot
        assert len(boot["sources"]) >= 10

        r_kw = httpx.post(
            f"{base}/api/keywords",
            json={"keyword": "kinh tế số", "action": "boost", "score_delta": 15},
            trust_env=False,
        )
        assert r_kw.status_code == 200
        assert any(k["keyword"] == "kinh tế số" for k in r_kw.json()["keywords"])
    finally:
        httpd.shutdown()
