const state = {
  tab: "hot",          // hot | latest | saved | digests
  category: null,
  sourceId: null,
  search: "",
  unreadOnly: false,
  dedupe: true,
  articles: [],
  digests: [],
  selectedId: null,
  selectedArticle: null,
  selectedDigest: null,
  sources: [],
  keywords: [],
  summary: { total_count: 0, unread_count: 0, saved_count: 0, hot_count: 0, categories: [] },
  settings: {},
  sync: { is_syncing: false, progress_text: "Sẵn sàng", proxy_auth_needed: false },
};

let searchTimer = null;
let wasSyncing = false;

async function api(path, options = {}) {
  const opts = {
    headers: { "Content-Type": "application/json" },
    ...options,
  };
  if (opts.body && typeof opts.body !== "string") {
    opts.body = JSON.stringify(opts.body);
  }
  const resp = await fetch(path, opts);
  const data = await resp.json();
  if (!resp.ok) {
    throw new Error(data.error || `HTTP ${resp.status}`);
  }
  return data;
}

function escapeHtml(str) {
  if (!str) return "";
  return String(str)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function formatRelativeTime(isoStr) {
  if (!isoStr) return "";
  const dt = new Date(isoStr);
  if (isNaN(dt.getTime())) return "";
  const diffSec = Math.max(0, Math.floor((Date.now() - dt.getTime()) / 1000));
  if (diffSec < 60) return "Vừa xong";
  const mins = Math.floor(diffSec / 60);
  if (mins < 60) return `${mins} phút trước`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours} giờ trước`;
  const days = Math.floor(hours / 24);
  if (days < 7) return `${days} ngày trước`;
  return dt.toLocaleDateString("vi-VN");
}

function formatFullTime(isoStr) {
  if (!isoStr) return "";
  const dt = new Date(isoStr);
  if (isNaN(dt.getTime())) return "";
  return dt.toLocaleString("vi-VN", {
    hour: "2-digit",
    minute: "2-digit",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
  });
}

function renderSimpleMarkdown(md) {
  if (!md) return "";
  const lines = md.split("\n");
  const out = [];
  for (const raw of lines) {
    const line = escapeHtml(raw.trim());
    if (!line) {
      out.push("<div style='height:8px'></div>");
    } else if (line.startsWith("### ")) {
      out.push(`<h3 style="margin:14px 0 6px; color:var(--accent)">${line.slice(4)}</h3>`);
    } else if (line.startsWith("## ")) {
      out.push(`<h2 style="margin:16px 0 8px; color:var(--accent)">${line.slice(3)}</h2>`);
    } else {
      const formatted = line
        .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
        .replace(/\*(.+?)\*/g, "<em>$1</em>");
      out.push(`<p style="margin-bottom:7px">${formatted}</p>`);
    }
  }
  return out.join("");
}

let toastTimer = null;
function showToast(msg) {
  const box = document.getElementById("toastBox");
  box.textContent = msg;
  box.classList.remove("hidden");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => box.classList.add("hidden"), 3200);
}

function applyThemeAndFont() {
  const theme = state.settings.theme || "dark";
  const fsize = state.settings.font_size || "medium";
  document.documentElement.setAttribute("data-theme", theme);
  document.documentElement.setAttribute("data-fontsize", fsize);
  document.querySelectorAll("[data-fsize]").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.fsize === fsize);
  });
}

function renderSyncStatus() {
  const dot = document.getElementById("syncDot");
  const txt = document.getElementById("syncText");
  const btn = document.getElementById("syncNowBtn");
  dot.classList.toggle("syncing", !!state.sync.is_syncing);
  txt.textContent = state.sync.progress_text || "Sẵn sàng";
  btn.disabled = !!state.sync.is_syncing;
  btn.textContent = state.sync.is_syncing ? "⏳ Đang tải..." : "🔄 Cập nhật";

  const banner = document.getElementById("proxyBanner");
  const ws = document.getElementById("workspace");
  if (state.sync.proxy_auth_needed) {
    banner.classList.remove("hidden");
    ws.classList.add("has-banner");
  } else {
    banner.classList.add("hidden");
    ws.classList.remove("has-banner");
  }
}

function renderSidebar() {
  document.getElementById("countHot").textContent = state.summary.hot_count || 0;
  document.getElementById("countUnread").textContent = state.summary.unread_count || 0;
  document.getElementById("countSaved").textContent = state.summary.saved_count || 0;

  ["hot", "latest", "digests", "saved"].forEach((t) => {
    const el = document.querySelector(`[data-tab="${t}"]`);
    if (el) {
      el.classList.toggle("active", state.tab === t && !state.category && !state.sourceId);
    }
  });

  // Categories
  const catBox = document.getElementById("categoryNavList");
  catBox.innerHTML = (state.summary.categories || [])
    .map((c) => {
      const isAct = state.category === c.category && !state.sourceId;
      return `
        <button class="nav-item ${isAct ? "active" : ""}" data-cat="${escapeHtml(c.category)}">
          <span class="nav-item-left">
            <span>#</span>
            <span class="nav-item-text">${escapeHtml(c.category)}</span>
          </span>
          <span class="nav-badge">${c.unread || 0}</span>
        </button>
      `;
    })
    .join("");

  catBox.querySelectorAll("[data-cat]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.category = btn.dataset.cat;
      state.sourceId = null;
      if (state.tab === "digests" || state.tab === "saved") state.tab = "hot";
      loadFeed();
    });
  });

  // Sources
  const enabledSources = state.sources.filter((s) => s.enabled);
  document.getElementById("sourceTotalLabel").textContent = `${enabledSources.length}`;
  const srcBox = document.getElementById("sourceNavList");
  srcBox.innerHTML = enabledSources
    .map((s) => {
      const isAct = state.sourceId === s.id;
      const hasErr = !!(s.last_error && s.last_error.length > 0);
      return `
        <button class="nav-item ${isAct ? "active" : ""}" data-srcid="${s.id}" title="${escapeHtml(s.last_error || s.name)}">
          <span class="nav-item-left">
            <span class="source-status-dot ${hasErr ? "error" : ""}"></span>
            <span class="nav-item-text">${escapeHtml(s.name)}</span>
          </span>
          <span class="nav-badge">${s.unread_count || 0}</span>
        </button>
      `;
    })
    .join("");

  srcBox.querySelectorAll("[data-srcid]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.sourceId = parseInt(btn.dataset.srcid, 10);
      state.category = null;
      if (state.tab === "digests" || state.tab === "saved") state.tab = "latest";
      loadFeed();
    });
  });
}

function updateFeedHeader() {
  const titleEl = document.getElementById("feedTitle");
  if (state.search) {
    titleEl.textContent = `🔍 "${state.search}"`;
  } else if (state.sourceId) {
    const src = state.sources.find((s) => s.id === state.sourceId);
    titleEl.textContent = src ? `📡 ${src.name}` : "Nguồn tin";
  } else if (state.category) {
    titleEl.textContent = `# ${state.category}`;
  } else if (state.tab === "hot") {
    titleEl.textContent = "🔥 Tin Hot trong ngày";
  } else if (state.tab === "latest") {
    titleEl.textContent = "⚡ Tin Mới nhất";
  } else if (state.tab === "saved") {
    titleEl.textContent = "⭐ Đã lưu đọc sau";
  } else if (state.tab === "digests") {
    titleEl.textContent = "📋 Bản tin Tổng hợp";
  }

  document.getElementById("dedupeChip").classList.toggle("active", state.dedupe);
  document.getElementById("dedupeChip").classList.toggle("hidden", state.tab !== "hot");
  document.getElementById("unreadOnlyChip").classList.toggle("active", state.unreadOnly);
  document.getElementById("feedFiltersBar").classList.toggle("hidden", state.tab === "digests");
  document.getElementById("markAllReadBtn").classList.toggle("hidden", state.tab === "digests");
}

function renderFeedList() {
  updateFeedHeader();
  const listEl = document.getElementById("feedList");

  if (state.tab === "digests") {
    document.getElementById("listCountLabel").textContent = `${state.digests.length} bản tin`;
    if (!state.digests.length) {
      listEl.innerHTML = `
        <div class="empty-state">
          <div class="empty-icon">📋</div>
          <div>Chưa có bản tin tổng hợp nào.</div>
          <button class="btn btn-primary btn-sm" onclick="triggerGenerateDigest()">Tạo Bản tin Nóng ngay</button>
        </div>
      `;
      return;
    }
    listEl.innerHTML = state.digests
      .map((d) => {
        const sel = state.selectedDigest && state.selectedDigest.id === d.id;
        return `
          <div class="article-card ${sel ? "selected" : ""}" data-digestid="${d.id}">
            <div class="card-meta">
              <span class="badge-hot">📋 ${d.article_count} tin nóng</span>
              <span>${escapeHtml(d.provider)}</span>
              <span>• ${formatRelativeTime(d.created_at)}</span>
            </div>
            <div class="card-title">${escapeHtml(d.title)}</div>
          </div>
        `;
      })
      .join("");

    listEl.querySelectorAll("[data-digestid]").forEach((el) => {
      el.addEventListener("click", () => {
        const id = parseInt(el.dataset.digestid, 10);
        const found = state.digests.find((d) => d.id === id);
        if (found) selectDigest(found);
      });
    });
    return;
  }

  document.getElementById("listCountLabel").textContent = `${state.articles.length} bài`;

  if (!state.articles.length) {
    listEl.innerHTML = `
      <div class="empty-state">
        <div class="empty-icon">${state.sync.is_syncing ? "⏳" : "📭"}</div>
        <div>${
          state.sync.is_syncing
            ? "Đang thu thập tin nóng từ các báo..."
            : "Chưa có bài viết khớp bộ lọc hiện tại."
        }</div>
        ${
          !state.sync.is_syncing
            ? `<button class="btn btn-sm btn-primary" onclick="triggerSyncNow()">🔄 Tải tin ngay</button>`
            : ""
        }
      </div>
    `;
    return;
  }

  listEl.innerHTML = state.articles
    .map((a) => {
      const sel = state.selectedId === a.id;
      const readCls = a.is_read ? "is-read" : "";
      const hotBadge =
        a.hot_score >= 22
          ? `<span class="badge-hot">🔥 ${a.hot_score.toFixed(0)}đ</span>`
          : `<span style="font-weight:600">${a.hot_score.toFixed(0)}đ</span>`;
      const clusterBadge =
        a.cluster_source_count > 1
          ? `<span class="badge-cluster">📰 ${a.cluster_source_count} báo đăng</span>`
          : "";
      const socialBadge =
        a.engagement_score >= 15
          ? `<span class="badge-social">▲ ${a.engagement_score}${
              a.comments_count ? ` • 💬 ${a.comments_count}` : ""
            }</span>`
          : "";

      return `
        <div class="article-card ${sel ? "selected" : ""} ${readCls}" data-aid="${a.id}">
          <div class="card-meta">
            ${!a.is_read ? `<span class="unread-dot" title="Chưa đọc"></span>` : ""}
            ${hotBadge}
            ${clusterBadge}
            ${socialBadge}
            <span>${escapeHtml(a.source_name)}</span>
            <span>• ${formatRelativeTime(a.published_at)}</span>
            ${a.is_saved ? `<span style="color:var(--amber)">★</span>` : ""}
          </div>
          <div class="card-body-row">
            <div class="card-text-col">
              <div class="card-title">${escapeHtml(a.title)}</div>
              ${a.summary ? `<div class="card-summary">${escapeHtml(a.summary)}</div>` : ""}
            </div>
            ${
              a.thumbnail_url
                ? `<img class="card-thumb" src="${escapeHtml(a.thumbnail_url)}" loading="lazy" onerror="this.style.display='none'" />`
                : ""
            }
          </div>
        </div>
      `;
    })
    .join("");

  listEl.querySelectorAll("[data-aid]").forEach((card) => {
    card.addEventListener("click", () => {
      selectArticle(parseInt(card.dataset.aid, 10));
    });
  });
}

function selectDigest(digest) {
  state.selectedDigest = digest;
  state.selectedId = null;
  state.selectedArticle = null;
  renderFeedList();

  document.getElementById("articleActionsBar").classList.add("hidden");
  document.getElementById("readerEmpty").classList.add("hidden");
  const container = document.getElementById("readerArticle");
  container.classList.remove("hidden");
  container.innerHTML = `
    <div class="reader-kicker">
      <span class="badge-hot">📋 Bản tin tổng hợp</span>
      <span>Nguồn xử lý: ${escapeHtml(digest.provider)}</span>
      <span>• ${formatFullTime(digest.created_at)}</span>
    </div>
    <h1 class="reader-headline">${escapeHtml(digest.title)}</h1>
    <div class="reader-content">${renderSimpleMarkdown(digest.content)}</div>
  `;
  document.getElementById("readerScroll").scrollTop = 0;
}

function renderSelectedArticle(art, isExtracting = false) {
  state.selectedArticle = art;
  document.getElementById("readerEmpty").classList.add("hidden");
  document.getElementById("articleActionsBar").classList.remove("hidden");

  const saveBtn = document.getElementById("saveArticleBtn");
  saveBtn.textContent = art.is_saved ? "★ Đã lưu" : "☆ Lưu";
  saveBtn.classList.toggle("active", !!art.is_saved);

  const container = document.getElementById("readerArticle");
  container.classList.remove("hidden");

  const aiHtml = art.ai_summary
    ? `
      <div class="ai-box">
        <div class="ai-box-header">
          <span>🤖 Tóm tắt ý chính</span>
        </div>
        <div class="ai-box-content">${escapeHtml(art.ai_summary)}</div>
      </div>
    `
    : "";

  const related = art.related_articles || [];
  const clusterHtml = related.length
    ? `
      <div class="cluster-box">
        <div class="cluster-box-title">
          📰 Các nguồn báo khác cùng đưa tin sự kiện này (${related.length + 1} nguồn)
        </div>
        ${related
          .map(
            (r) => `
            <div class="cluster-item">
              <a href="#" data-relid="${r.id}">${escapeHtml(r.title)}</a>
              <span style="color:var(--text-muted); white-space:nowrap; font-size:12px;">
                ${escapeHtml(r.source_name)} • ${formatRelativeTime(r.published_at)}
              </span>
            </div>
          `
          )
          .join("")}
      </div>
    `
    : "";

  const hasClean = art.clean_content && art.clean_content.trim().length > 80;
  const heroImg =
    art.thumbnail_url && (!hasClean || !art.clean_content.includes(art.thumbnail_url))
      ? `<img class="reader-hero-img" src="${escapeHtml(art.thumbnail_url)}" onerror="this.style.display='none'" />`
      : "";

  let bodySection = "";
  if (hasClean) {
    bodySection = `<div class="reader-content">${art.clean_content}</div>`;
  } else if (isExtracting) {
    bodySection = `
      <div style="padding:22px; text-align:center; color:var(--text-muted); border:1px dashed var(--border); border-radius:10px;">
        ⏳ Đang tải và lọc sạch quảng cáo từ bài viết gốc...
      </div>
    `;
  } else {
    bodySection = `
      <div style="padding:20px; background:var(--bg-elevated); border:1px solid var(--border); border-radius:10px; margin-top:14px;">
        <p style="color:var(--text-secondary); margin-bottom:12px;">
          Trang gốc sử dụng định dạng đặc thù hoặc chưa tải toàn văn. Bạn có thể mở trực tiếp bài báo gốc hoặc thử trích xuất lại.
        </p>
        <div style="display:flex; gap:8px;">
          <button class="btn btn-primary btn-sm" onclick="openOriginalUrl()">↗ Đọc trên trang gốc</button>
          <button class="btn btn-sm" onclick="manualExtractArticle()">📖 Thử tải lại chế độ sạch</button>
        </div>
      </div>
    `;
  }

  container.innerHTML = `
    <div class="reader-kicker">
      <span class="badge-hot">🔥 ${art.hot_score.toFixed(1)} điểm Hot</span>
      <span style="font-weight:600; color:var(--text-primary)">${escapeHtml(art.source_name)}</span>
      <span>• ${escapeHtml(art.category || "")}</span>
      <span>• ${formatFullTime(art.published_at)}</span>
    </div>
    <h1 class="reader-headline">${escapeHtml(art.title)}</h1>
    ${aiHtml}
    ${clusterHtml}
    ${art.summary ? `<div class="reader-lead">${escapeHtml(art.summary)}</div>` : ""}
    ${heroImg}
    ${bodySection}
  `;

  container.querySelectorAll("[data-relid]").forEach((link) => {
    link.addEventListener("click", (e) => {
      e.preventDefault();
      selectArticle(parseInt(link.dataset.relid, 10));
    });
  });
}

async function selectArticle(articleId) {
  state.selectedId = articleId;
  state.selectedDigest = null;

  // Optimistically mark read in list
  const idx = state.articles.findIndex((a) => a.id === articleId);
  if (idx >= 0 && !state.articles[idx].is_read) {
    state.articles[idx].is_read = 1;
  }
  renderFeedList();

  try {
    const { article } = await api(`/api/articles/${articleId}`);
    document.getElementById("readerScroll").scrollTop = 0;

    if (!article.is_read) {
      api(`/api/articles/${articleId}/state`, {
        method: "POST",
        body: { is_read: true },
      }).then((res) => {
        state.summary = res.summary;
        renderSidebar();
      });
    }

    const needsExtract = !article.clean_content || article.clean_content.trim().length < 120;
    renderSelectedArticle(article, needsExtract);

    if (needsExtract) {
      const extRes = await api(`/api/articles/${articleId}/extract`, { method: "POST" });
      if (state.selectedId === articleId && extRes.article) {
        renderSelectedArticle(extRes.article, false);
      }
    }
  } catch (err) {
    showToast(`Lỗi mở bài viết: ${err.message}`);
  }
}

async function manualExtractArticle() {
  if (!state.selectedArticle) return;
  const aid = state.selectedArticle.id;
  renderSelectedArticle(state.selectedArticle, true);
  try {
    const res = await api(`/api/articles/${aid}/extract`, { method: "POST" });
    if (res.error) showToast(res.error);
    if (res.article && state.selectedId === aid) {
      renderSelectedArticle(res.article, false);
    }
  } catch (err) {
    showToast(`Không thể trích xuất: ${err.message}`);
  }
}

async function summarizeCurrentArticle() {
  if (!state.selectedArticle) return;
  const aid = state.selectedArticle.id;
  const btn = document.getElementById("summarizeBtn");
  btn.disabled = true;
  btn.textContent = "⏳ Đang tóm tắt...";
  try {
    const res = await api(`/api/articles/${aid}/summarize`, { method: "POST" });
    if (res.article && state.selectedId === aid) {
      renderSelectedArticle(res.article, false);
      showToast(`Đã tóm tắt (${res.provider})`);
    }
  } catch (err) {
    showToast(`Lỗi tóm tắt: ${err.message}`);
  } finally {
    btn.disabled = false;
    btn.textContent = "🤖 Tóm tắt nhanh";
  }
}

async function toggleSaveCurrentArticle() {
  if (!state.selectedArticle) return;
  const aid = state.selectedArticle.id;
  const nextSaved = !state.selectedArticle.is_saved;
  const res = await api(`/api/articles/${aid}/state`, {
    method: "POST",
    body: { is_saved: nextSaved },
  });
  state.selectedArticle = res.article;
  state.summary = res.summary;
  const item = state.articles.find((a) => a.id === aid);
  if (item) item.is_saved = nextSaved ? 1 : 0;
  renderSidebar();
  renderFeedList();
  renderSelectedArticle(res.article, false);
  showToast(nextSaved ? "★ Đã lưu vào mục Đọc sau" : "Đã bỏ lưu bài viết");
}

function openOriginalUrl() {
  if (state.selectedArticle && state.selectedArticle.url) {
    window.open(state.selectedArticle.url, "_blank", "noopener,noreferrer");
  }
}

async function loadFeed() {
  renderSidebar();
  updateFeedHeader();

  if (state.tab === "digests") {
    const data = await api("/api/digests");
    state.digests = data.digests || [];
    renderFeedList();
    if (state.digests.length && !state.selectedDigest) {
      selectDigest(state.digests[0]);
    }
    return;
  }

  const params = new URLSearchParams({
    tab: state.tab,
    unread_only: String(state.unreadOnly),
    dedupe: String(state.dedupe),
    limit: "90",
  });
  if (state.category) params.set("category", state.category);
  if (state.sourceId) params.set("source_id", String(state.sourceId));
  if (state.search) params.set("search", state.search);

  const data = await api(`/api/articles?${params.toString()}`);
  state.articles = data.articles || [];
  state.summary = data.summary || state.summary;
  renderSidebar();
  renderFeedList();

  if (state.articles.length && !state.selectedId) {
    selectArticle(state.articles[0].id);
  }
}

async function triggerSyncNow() {
  await api("/api/sync", { method: "POST", body: {} });
  state.sync.is_syncing = true;
  state.sync.progress_text = "Đang kết nối nguồn tin...";
  renderSyncStatus();
  pollSyncLoop();
}

async function triggerGenerateDigest() {
  const btn = document.getElementById("generateDigestBtn");
  btn.disabled = true;
  btn.textContent = "⏳ Đang tổng hợp...";
  try {
    const res = await api("/api/digests/generate", { method: "POST", body: {} });
    state.tab = "digests";
    state.category = null;
    state.sourceId = null;
    await loadFeed();
    if (res.digest) selectDigest(res.digest);
    showToast("Đã tạo Bản tin Tổng hợp mới!");
  } catch (err) {
    showToast(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "📋 Tổng hợp nhanh";
  }
}

let pollActive = false;
async function pollSyncLoop() {
  if (pollActive) return;
  pollActive = true;
  try {
    while (true) {
      const data = await api("/api/sync/status");
      state.sync = data.sync;
      state.summary = data.summary;
      renderSyncStatus();
      renderSidebar();

      if (wasSyncing && !state.sync.is_syncing) {
        const boot = await api("/api/bootstrap");
        state.sources = boot.sources;
        await loadFeed();
      }
      wasSyncing = !!state.sync.is_syncing;

      if (!state.sync.is_syncing) break;
      await new Promise((r) => setTimeout(r, 1500));
    }
  } catch (_) {
    // ignore transient poll errors
  } finally {
    pollActive = false;
  }
}

/* Settings Modal */
function openSettingsModal(tabName = "sources") {
  document.getElementById("settingsModal").classList.remove("hidden");
  switchModalTab(tabName);
  populateSettingsFields();
  renderSourcesTable();
  renderKeywordsTable();
}

function switchModalTab(tabName) {
  document.querySelectorAll(".modal-tab").forEach((b) => {
    b.classList.toggle("active", b.dataset.mtab === tabName);
  });
  document.querySelectorAll(".mtab-pane").forEach((p) => {
    p.classList.toggle("hidden", p.id !== `mtab-${tabName}`);
  });
}

function populateSettingsFields() {
  const s = state.settings;
  document.getElementById("setRefreshMin").value = s.refresh_interval_minutes || "20";
  document.getElementById("setMaxPerSource").value = s.max_articles_per_source || "25";
  document.getElementById("setEnableNotify").value = s.enable_notifications || "true";
  document.getElementById("setNotifyThreshold").value = s.notification_threshold || "75";
  document.getElementById("setAiProvider").value = s.ai_provider || "gemini";
  document.getElementById("setAiModel").value = s.ai_model || "gemini-2.5-flash";
  document.getElementById("setAiKey").value = s.ai_api_key || "";
  document.getElementById("setAiBaseUrl").value = s.ai_base_url || "http://localhost:11434/v1";
  document.getElementById("setProxyMode").value = s.proxy_mode || "auto";
  document.getElementById("setProxyUrl").value = s.proxy_url || "";
}

function renderSourcesTable() {
  const box = document.getElementById("sourcesTableList");
  box.innerHTML = state.sources
    .map(
      (s) => `
      <div class="table-row">
        <div style="min-width:0; flex:1">
          <div style="font-weight:600; display:flex; align-items:center; gap:7px;">
            <span class="source-status-dot ${s.last_error ? "error" : ""}"></span>
            <span>${escapeHtml(s.name)}</span>
            <span class="nav-badge">${escapeHtml(s.category)} • ${escapeHtml(s.type.toUpperCase())}</span>
          </div>
          <div style="font-size:11.5px; color:var(--text-muted); overflow:hidden; text-overflow:ellipsis; white-space:nowrap;">
            ${escapeHtml(s.url)}
            ${s.last_error ? `<span style="color:var(--danger)"> — ${escapeHtml(s.last_error)}</span>` : ""}
          </div>
        </div>
        <div style="display:flex; align-items:center; gap:6px;">
          <button class="btn btn-sm ${s.enabled ? "active" : ""}" data-togglesrc="${s.id}">
            ${s.enabled ? "Đang bật" : "Đang tắt"}
          </button>
          <button class="btn btn-sm btn-ghost" data-delsrc="${s.id}" title="Xóa nguồn">🗑️</button>
        </div>
      </div>
    `
    )
    .join("");

  box.querySelectorAll("[data-togglesrc]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = parseInt(btn.dataset.togglesrc, 10);
      const src = state.sources.find((x) => x.id === id);
      if (!src) return;
      const res = await api(`/api/sources/${id}`, {
        method: "POST",
        body: { enabled: src.enabled ? 0 : 1 },
      });
      state.sources = res.sources;
      renderSourcesTable();
      renderSidebar();
    });
  });

  box.querySelectorAll("[data-delsrc]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = parseInt(btn.dataset.delsrc, 10);
      const res = await api(`/api/sources/${id}`, { method: "DELETE" });
      state.sources = res.sources;
      state.summary = res.summary;
      renderSourcesTable();
      await loadFeed();
      showToast("Đã xóa nguồn tin");
    });
  });
}

function renderKeywordsTable() {
  const box = document.getElementById("keywordsTableList");
  if (!state.keywords.length) {
    box.innerHTML = `<div class="table-row" style="color:var(--text-muted)">Chưa có từ khóa nào.</div>`;
    return;
  }
  box.innerHTML = state.keywords
    .map((k) => {
      let badge = `🔥 Tăng điểm (+${k.score_delta}đ)`;
      if (k.action === "notify") badge = `🔔 Báo nóng (+${k.score_delta}đ)`;
      if (k.action === "mute") badge = `🚫 Đang chặn tin`;
      return `
        <div class="table-row">
          <div>
            <strong>${escapeHtml(k.keyword)}</strong>
            <span class="nav-badge" style="margin-left:8px">${badge}</span>
          </div>
          <button class="btn btn-sm btn-ghost" data-delkw="${k.id}">🗑️ Xóa</button>
        </div>
      `;
    })
    .join("");

  box.querySelectorAll("[data-delkw]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const id = parseInt(btn.dataset.delkw, 10);
      const res = await api(`/api/keywords/${id}`, { method: "DELETE" });
      state.keywords = res.keywords;
      renderKeywordsTable();
      await loadFeed();
    });
  });
}

function bindEvents() {
  // Primary tabs
  ["hot", "latest", "digests", "saved"].forEach((t) => {
    document.querySelector(`[data-tab="${t}"]`).addEventListener("click", () => {
      state.tab = t;
      state.category = null;
      state.sourceId = null;
      loadFeed();
    });
  });

  // Search
  const searchInput = document.getElementById("searchInput");
  const clearBtn = document.getElementById("searchClearBtn");
  searchInput.addEventListener("input", () => {
    clearBtn.classList.toggle("hidden", !searchInput.value);
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => {
      state.search = searchInput.value.trim();
      if (state.tab === "digests") state.tab = "hot";
      loadFeed();
    }, 260);
  });
  clearBtn.addEventListener("click", () => {
    searchInput.value = "";
    state.search = "";
    clearBtn.classList.add("hidden");
    loadFeed();
  });

  // Topbar actions
  document.getElementById("syncNowBtn").addEventListener("click", triggerSyncNow);
  document.getElementById("generateDigestBtn").addEventListener("click", triggerGenerateDigest);
  document.getElementById("themeToggleBtn").addEventListener("click", async () => {
    const next = (state.settings.theme || "dark") === "dark" ? "light" : "dark";
    const res = await api("/api/settings", { method: "POST", body: { theme: next } });
    state.settings = res.settings;
    applyThemeAndFont();
  });

  // Font size buttons
  document.querySelectorAll("[data-fsize]").forEach((btn) => {
    btn.addEventListener("click", async () => {
      const fsize = btn.dataset.fsize;
      const res = await api("/api/settings", { method: "POST", body: { font_size: fsize } });
      state.settings = res.settings;
      applyThemeAndFont();
    });
  });

  // Feed filters
  document.getElementById("dedupeChip").addEventListener("click", () => {
    state.dedupe = !state.dedupe;
    loadFeed();
  });
  document.getElementById("unreadOnlyChip").addEventListener("click", () => {
    state.unreadOnly = !state.unreadOnly;
    loadFeed();
  });
  document.getElementById("markAllReadBtn").addEventListener("click", async () => {
    await api("/api/articles/mark-all-read", {
      method: "POST",
      body: { category: state.category, source_id: state.sourceId },
    });
    await loadFeed();
    showToast("Đã đánh dấu tất cả là đã đọc");
  });

  // Reader actions
  document.getElementById("extractCleanBtn").addEventListener("click", manualExtractArticle);
  document.getElementById("summarizeBtn").addEventListener("click", summarizeCurrentArticle);
  document.getElementById("saveArticleBtn").addEventListener("click", toggleSaveCurrentArticle);
  document.getElementById("openOriginalBtn").addEventListener("click", openOriginalUrl);

  // Settings Modal triggers
  document.getElementById("openSettingsBtn").addEventListener("click", () => openSettingsModal("sources"));
  document.getElementById("quickAddSourceBtn").addEventListener("click", () => openSettingsModal("sources"));
  document.getElementById("quickKeywordsBtn").addEventListener("click", () => openSettingsModal("keywords"));
  document.getElementById("openProxySettingsBtn").addEventListener("click", () => openSettingsModal("network"));
  document.getElementById("closeSettingsBtn").addEventListener("click", () => {
    document.getElementById("settingsModal").classList.add("hidden");
  });
  document.querySelectorAll(".modal-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchModalTab(btn.dataset.mtab));
  });

  // Add Source
  document.getElementById("addSourceSubmitBtn").addEventListener("click", async () => {
    const name = document.getElementById("srcName").value.trim();
    const url = document.getElementById("srcUrl").value.trim();
    const category = document.getElementById("srcCategory").value.trim();
    const type = document.getElementById("srcType").value;
    const weight = parseFloat(document.getElementById("srcWeight").value || "14");
    if (!name || !url) {
      showToast("Vui lòng nhập Tên nguồn và URL");
      return;
    }
    try {
      const res = await api("/api/sources", {
        method: "POST",
        body: { name, url, category, type, weight },
      });
      state.sources = res.sources;
      document.getElementById("srcName").value = "";
      document.getElementById("srcUrl").value = "";
      renderSourcesTable();
      renderSidebar();
      showToast("Đã thêm nguồn mới và bắt đầu thu thập!");
      pollSyncLoop();
    } catch (err) {
      showToast(err.message);
    }
  });

  // Add Keyword
  document.getElementById("addKwSubmitBtn").addEventListener("click", async () => {
    const keyword = document.getElementById("kwText").value.trim();
    const action = document.getElementById("kwAction").value;
    if (!keyword) return;
    const delta = action === "notify" ? 25 : action === "boost" ? 12 : -100;
    const res = await api("/api/keywords", {
      method: "POST",
      body: { keyword, action, score_delta: delta },
    });
    state.keywords = res.keywords;
    document.getElementById("kwText").value = "";
    renderKeywordsTable();
    await loadFeed();
    showToast("Đã lưu quy tắc từ khóa!");
  });

  // Save AI & General settings
  document.getElementById("saveGeneralSettingsBtn").addEventListener("click", async () => {
    const payload = {
      refresh_interval_minutes: document.getElementById("setRefreshMin").value,
      max_articles_per_source: document.getElementById("setMaxPerSource").value,
      enable_notifications: document.getElementById("setEnableNotify").value,
      notification_threshold: document.getElementById("setNotifyThreshold").value,
      ai_provider: document.getElementById("setAiProvider").value,
      ai_model: document.getElementById("setAiModel").value,
      ai_api_key: document.getElementById("setAiKey").value,
      ai_base_url: document.getElementById("setAiBaseUrl").value,
    };
    const res = await api("/api/settings", { method: "POST", body: payload });
    state.settings = res.settings;
    showToast("Đã lưu cài đặt thành công!");
  });

  // Save Network / Proxy settings
  document.getElementById("saveNetworkSettingsBtn").addEventListener("click", async () => {
    const payload = {
      proxy_mode: document.getElementById("setProxyMode").value,
      proxy_url: document.getElementById("setProxyUrl").value.trim(),
    };
    const res = await api("/api/settings", { method: "POST", body: payload });
    state.settings = res.settings;
    document.getElementById("settingsModal").classList.add("hidden");
    showToast("Đã lưu cấu hình mạng — Đang tải lại nguồn tin...");
    await triggerSyncNow();
  });

  // Keyboard shortcuts
  document.addEventListener("keydown", (e) => {
    const tag = (e.target.tagName || "").toLowerCase();
    if (tag === "input" || tag === "textarea" || tag === "select") {
      if (e.key === "Escape") e.target.blur();
      return;
    }
    if (!document.getElementById("settingsModal").classList.contains("hidden")) {
      if (e.key === "Escape") document.getElementById("settingsModal").classList.add("hidden");
      return;
    }

    if (e.key === "/") {
      e.preventDefault();
      searchInput.focus();
    } else if (e.key === "j" || e.key === "J") {
      moveSelection(1);
    } else if (e.key === "k" || e.key === "K") {
      moveSelection(-1);
    } else if (e.key === " ") {
      e.preventDefault();
      document.getElementById("readerScroll").scrollBy({ top: 380, behavior: "smooth" });
    } else if (e.key === "b" || e.key === "B") {
      toggleSaveCurrentArticle();
    } else if (e.key === "s" || e.key === "S") {
      summarizeCurrentArticle();
    } else if (e.key === "o" || e.key === "O") {
      openOriginalUrl();
    } else if (e.key === "r" || e.key === "R") {
      triggerSyncNow();
    }
  });
}

function moveSelection(delta) {
  if (!state.articles.length || state.tab === "digests") return;
  const curIdx = state.articles.findIndex((a) => a.id === state.selectedId);
  const nextIdx = Math.min(state.articles.length - 1, Math.max(0, curIdx + delta));
  const target = state.articles[nextIdx];
  if (target && target.id !== state.selectedId) {
    selectArticle(target.id);
    const card = document.querySelector(`[data-aid="${target.id}"]`);
    if (card) card.scrollIntoView({ block: "nearest" });
  }
}

async function initApp() {
  bindEvents();
  const boot = await api("/api/bootstrap");
  state.settings = boot.settings || {};
  state.summary = boot.summary || state.summary;
  state.sources = boot.sources || [];
  state.keywords = boot.keywords || [];
  state.sync = boot.sync || state.sync;
  wasSyncing = !!state.sync.is_syncing;

  applyThemeAndFont();
  renderSyncStatus();
  await loadFeed();

  if (state.sync.is_syncing) {
    pollSyncLoop();
  }
  setInterval(() => {
    if (!pollActive) pollSyncLoop();
  }, 20000);
}

initApp();
