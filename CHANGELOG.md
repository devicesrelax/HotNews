# Changelog

All notable changes to **HotNews** will be documented in this file.

## [1.0.0] - 2026-12-07

### Added
- **Multi-Source News Aggregation:** Built-in async collectors for RSS/Atom feeds, Hacker News API, Reddit subreddits, and custom HTML scraper sources (16 curated Vietnamese & international sources pre-configured).
- **Cross-Source Event Clustering & Hotness Engine:** Automatic Jaccard title clustering across newspapers to detect breaking multi-source events and compute time-decayed Hot scores.
- **Clean Reader Mode:** Ad-free, distraction-free article body and hero image extraction from original web pages.
- **AI & Local Smart Summarization:** 3–4 bullet article summaries and categorized Daily Executive Digests via local extractive ranking (free/offline) or optional Google Gemini, OpenAI-compatible, and Ollama models.
- **Local-First SQLite + FTS5 Search:** Instant full-text search across titles, summaries, and extracted articles.
- **Windows Desktop Integration:** Standalone Edge WebView2 application window, `PySide6` System Tray background mode, Windows Toast breaking-news alerts, Windows Root Certificate Store TLS support, and enterprise HTTP Proxy configuration.
