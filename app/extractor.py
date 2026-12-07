import html
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin

from app.http_client import create_async_client

SKIP_SUBTREE_TAGS = {
    "script", "style", "iframe", "form", "button", "nav", "footer",
    "aside", "noscript", "svg", "header", "canvas", "select", "input",
}

VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}

ALLOWED_READER_TAGS = {
    "p", "h2", "h3", "h4", "ul", "ol", "li", "blockquote",
    "strong", "b", "em", "i", "a", "img", "figure", "figcaption",
    "pre", "code", "br",
}

JUNK_CLASS_PATTERNS = re.compile(
    r"(related|tinlienquan|advertisement|banner|social|share|comment|sidebar|breadcrumb|newsletter|popup|promo|author-box|tags-list)",
    re.IGNORECASE,
)

ARTICLE_CLASS_PATTERNS = re.compile(
    r"(fck_detail|detail-content|singular-content|detail-cmain|article-body|article-content|entry-content|post-content|main-content|cms-body|content-detail)",
    re.IGNORECASE,
)


@dataclass
class DomNode:
    tag: str
    attrs: Dict[str, str] = field(default_factory=dict)
    children: List["DomNode | str"] = field(default_factory=list)
    parent: Optional["DomNode"] = None

    def text_content(self) -> str:
        parts: List[str] = []
        for ch in self.children:
            if isinstance(ch, str):
                parts.append(ch)
            elif ch.tag not in SKIP_SUBTREE_TAGS:
                parts.append(ch.text_content())
        return " ".join(p for p in parts if p)

    def paragraph_text_len(self) -> int:
        total = 0
        for ch in self.children:
            if isinstance(ch, DomNode):
                if ch.tag in SKIP_SUBTREE_TAGS or _is_junk_node(ch):
                    continue
                if ch.tag == "p":
                    txt = ch.text_content().strip()
                    if len(txt) >= 25:
                        total += len(txt)
                else:
                    total += ch.paragraph_text_len()
        return total

    def link_text_len(self) -> int:
        total = 0
        for ch in self.children:
            if isinstance(ch, DomNode):
                if ch.tag == "a":
                    total += len(ch.text_content().strip())
                else:
                    total += ch.link_text_len()
        return total


class _DomBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = DomNode(tag="root")
        self.current = self.root
        self.og_image = ""

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_dict = {k.lower(): (v or "") for k, v in attrs if k}
        if t == "meta" and not self.og_image:
            prop = attr_dict.get("property", "").lower() or attr_dict.get("name", "").lower()
            if prop in ("og:image", "twitter:image") and attr_dict.get("content"):
                self.og_image = attr_dict["content"].strip()

        node = DomNode(tag=t, attrs=attr_dict, parent=self.current)
        self.current.children.append(node)
        if t not in VOID_TAGS:
            self.current = node

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        cur = self.current
        while cur.parent is not None:
            if cur.tag == t:
                self.current = cur.parent
                return
            cur = cur.parent

    def handle_data(self, data: str) -> None:
        if data:
            self.current.children.append(data)


def _is_junk_node(node: DomNode) -> bool:
    if node.tag in SKIP_SUBTREE_TAGS:
        return True
    cls_id = f"{node.attrs.get('class', '')} {node.attrs.get('id', '')}"
    if cls_id.strip() and JUNK_CLASS_PATTERNS.search(cls_id):
        return True
    return False


def _render_clean_node(node: DomNode, base_url: str) -> str:
    if _is_junk_node(node):
        return ""

    t = node.tag
    if t == "img":
        src = (
            node.attrs.get("data-src")
            or node.attrs.get("data-original")
            or node.attrs.get("data-lazy-src")
            or node.attrs.get("src")
            or ""
        ).strip()
        if not src or src.startswith("data:image/gif") or "1x1" in src or "pixel" in src.lower():
            return ""
        if base_url and not src.startswith(("http://", "https://", "data:")):
            src = urljoin(base_url, src)
        alt = html.escape(node.attrs.get("alt", ""), quote=True)
        return f'<img src="{html.escape(src, quote=True)}" alt="{alt}" loading="lazy" />'

    if t == "br":
        return "<br/>"

    inner_parts: List[str] = []
    for ch in node.children:
        if isinstance(ch, str):
            inner_parts.append(html.escape(ch))
        else:
            rendered = _render_clean_node(ch, base_url)
            if rendered:
                inner_parts.append(rendered)

    inner_html = "".join(inner_parts)
    if not inner_html.strip() and t not in ("img", "br"):
        return ""

    if t == "a":
        href = node.attrs.get("href", "").strip()
        if href and base_url and not href.startswith(("http://", "https://", "#", "mailto:")):
            href = urljoin(base_url, href)
        if href.startswith(("http://", "https://")):
            return f'<a href="{html.escape(href, quote=True)}" target="_blank" rel="noopener noreferrer">{inner_html}</a>'
        return inner_html

    if t in ALLOWED_READER_TAGS:
        return f"<{t}>{inner_html}</{t}>"

    # Unwrap container tags (div, span, section, article, etc.) while preserving children
    return inner_html


def strip_html_to_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    builder = _DomBuilder()
    try:
        builder.feed(raw_html)
    except Exception:
        cleaned = re.sub(r"<[^>]+>", " ", raw_html)
        return re.sub(r"\s+", " ", html.unescape(cleaned)).strip()
    txt = builder.root.text_content()
    return re.sub(r"\s+", " ", html.unescape(txt)).strip()


def extract_first_image(raw_html: str, base_url: str = "") -> str:
    if not raw_html:
        return ""
    builder = _DomBuilder()
    try:
        builder.feed(raw_html)
    except Exception:
        return ""

    stack: List[DomNode] = [builder.root]
    while stack:
        cur = stack.pop(0)
        if cur.tag == "img":
            src = (
                cur.attrs.get("data-src")
                or cur.attrs.get("data-original")
                or cur.attrs.get("src")
                or ""
            ).strip()
            if src and not src.startswith("data:image/gif") and "1x1" not in src and "pixel" not in src.lower():
                if base_url and not src.startswith(("http://", "https://", "data:")):
                    src = urljoin(base_url, src)
                return src
        for ch in cur.children:
            if isinstance(ch, DomNode):
                stack.append(ch)
    return ""


def sanitize_reader_html(raw_html: str, base_url: str = "") -> str:
    if not raw_html:
        return ""
    builder = _DomBuilder()
    try:
        builder.feed(raw_html)
    except Exception:
        return ""
    return _render_clean_node(builder.root, base_url=base_url).strip()


def extract_article_links_from_page(page_html: str, base_url: str, keyword_hint: str = "") -> List[Tuple[str, str]]:
    """Extract (title, full_url) pairs from any HTML news listing page."""
    builder = _DomBuilder()
    builder.feed(page_html)

    results: List[Tuple[str, str]] = []
    seen = set()

    def walk(node: DomNode, inside_heading_or_article: bool) -> None:
        if node.tag in ("nav", "footer", "script", "style", "aside"):
            return
        in_good = inside_heading_or_article or node.tag in ("article", "h1", "h2", "h3", "h4") or bool(
            re.search(r"(title|news|post|story|item)", node.attrs.get("class", ""), re.I)
        )
        if node.tag == "a":
            href = (node.attrs.get("href") or "").strip()
            title = re.sub(r"\s+", " ", node.text_content()).strip()
            if not title:
                title = (node.attrs.get("title") or "").strip()
            if href and len(title) >= 22 and (in_good or not keyword_hint):
                if not keyword_hint or keyword_hint.lower() in f"{node.attrs.get('class', '')} {href}".lower():
                    full_url = urljoin(base_url, href)
                    if full_url.startswith(("http://", "https://")) and full_url not in seen:
                        seen.add(full_url)
                        results.append((title, full_url))
            return

        for ch in node.children:
            if isinstance(ch, DomNode):
                walk(ch, in_good)

    walk(builder.root, False)
    return results


def _find_best_article_node(root: DomNode) -> Optional[DomNode]:
    explicit_matches: List[Tuple[int, DomNode]] = []
    density_candidates: List[Tuple[float, DomNode]] = []

    def traverse(node: DomNode) -> None:
        if node.tag in SKIP_SUBTREE_TAGS or _is_junk_node(node):
            return

        cls_id = f"{node.attrs.get('class', '')} {node.attrs.get('id', '')}"
        itemprop = node.attrs.get("itemprop", "")
        if ARTICLE_CLASS_PATTERNS.search(cls_id) or itemprop == "articleBody":
            p_len = node.paragraph_text_len()
            if p_len >= 160:
                explicit_matches.append((p_len, node))

        if node.tag in ("article", "main", "div", "section"):
            p_len = node.paragraph_text_len()
            if p_len >= 180:
                link_len = node.link_text_len()
                link_ratio = min(0.9, link_len / max(1, p_len + link_len))
                score = p_len * (1.0 - link_ratio)
                if node.tag == "article":
                    score *= 1.35
                elif node.tag == "main":
                    score *= 1.15
                density_candidates.append((score, node))

        for ch in node.children:
            if isinstance(ch, DomNode):
                traverse(ch)

    traverse(root)

    if explicit_matches:
        explicit_matches.sort(key=lambda x: x[0], reverse=True)
        return explicit_matches[0][1]

    if density_candidates:
        density_candidates.sort(key=lambda x: x[0], reverse=True)
        return density_candidates[0][1]

    return None


async def extract_clean_article(url: str) -> Tuple[str, str]:
    """
    Fetch original article webpage and return (clean_reader_html, og_thumbnail_url).
    Removes ads, scripts, popups, sidebars, and related-link clutter.
    """
    async with create_async_client(timeout=16.0) as client:
        resp = await client.get(url)
        resp.raise_for_status()
        final_url = str(resp.url)
        page_html = resp.text

    builder = _DomBuilder()
    builder.feed(page_html)
    og_img = urljoin(final_url, builder.og_image) if builder.og_image else ""

    best_node = _find_best_article_node(builder.root)
    if best_node is None:
        return "", og_img

    clean_html = _render_clean_node(best_node, base_url=final_url).strip()
    return clean_html, og_img
