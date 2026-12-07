import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List


def _local_name(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1].lower()
    if ":" in tag:
        return tag.split(":", 1)[1].lower()
    return tag.lower()


def _parse_date_to_iso(raw_date: str) -> str:
    if not raw_date:
        return datetime.now(timezone.utc).isoformat()
    raw = raw_date.strip()
    # RFC 2822 (RSS pubDate)
    try:
        dt = parsedate_to_datetime(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        dt_utc = dt.astimezone(timezone.utc)
        return now.isoformat() if dt_utc > now else dt_utc.isoformat()
    except Exception:
        pass

    # ISO 8601 (Atom updated/published)
    try:
        cleaned = raw.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        dt_utc = dt.astimezone(timezone.utc)
        return now.isoformat() if dt_utc > now else dt_utc.isoformat()
    except Exception:
        pass

    return datetime.now(timezone.utc).isoformat()


def _clean_xml_bytes(content: bytes) -> str:
    text = content.decode("utf-8", errors="replace").lstrip("\ufeff \t\r\n")
    # Strip invalid XML 1.0 control characters
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    return text


def parse_feed_xml(content: bytes) -> List[Dict[str, Any]]:
    """
    Zero-dependency RSS 2.0, RSS 1.0 (RDF), and Atom 1.0 XML parser.
    Returns normalized list of dicts: title, link, description, content_html, thumbnail, published_at.
    """
    xml_text = _clean_xml_bytes(content)
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        # Attempt minimal entity cleanup for non-strict feeds
        fixed = re.sub(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;)", "&amp;", xml_text)
        root = ET.fromstring(fixed)

    root_name = _local_name(root.tag)
    entries: List[ET.Element] = []

    if root_name == "feed":
        # Atom feed
        entries = [el for el in root.iter() if _local_name(el.tag) == "entry"]
    else:
        # RSS 2.0 or RDF
        entries = [el for el in root.iter() if _local_name(el.tag) == "item"]

    results: List[Dict[str, Any]] = []
    for item in entries:
        title = ""
        link = ""
        description = ""
        content_html = ""
        thumbnail = ""
        pub_raw = ""

        for child in list(item):
            cname = _local_name(child.tag)
            ctext = (child.text or "").strip()

            if cname == "title" and not title:
                title = "".join(child.itertext()).strip()
            elif cname == "link":
                href = (child.attrib.get("href") or "").strip()
                rel = (child.attrib.get("rel") or "alternate").strip()
                if href:
                    if rel == "alternate" or not link:
                        link = href
                elif ctext and not link:
                    link = ctext
            elif cname in ("description", "summary") and not description:
                description = "".join(child.itertext()).strip()
            elif cname in ("encoded", "content"):
                body = "".join(child.itertext()).strip()
                if body and len(body) > len(content_html):
                    content_html = body
                # Also check media:content url attribute for image
                m_url = (child.attrib.get("url") or "").strip()
                m_type = (child.attrib.get("type") or child.attrib.get("medium") or "").lower()
                if m_url and not thumbnail and ("image" in m_type or m_url.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))):
                    thumbnail = m_url
            elif cname == "thumbnail" and not thumbnail:
                m_url = (child.attrib.get("url") or ctext).strip()
                if m_url:
                    thumbnail = m_url
            elif cname == "enclosure" and not thumbnail:
                e_url = (child.attrib.get("url") or child.attrib.get("href") or "").strip()
                e_type = (child.attrib.get("type") or "").lower()
                if e_url and ("image" in e_type or e_url.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))):
                    thumbnail = e_url
            elif cname in ("pubdate", "published", "updated", "date") and not pub_raw:
                pub_raw = ctext

        if not title or not link:
            continue

        results.append(
            {
                "title": title,
                "link": link,
                "description": content_html or description,
                "content_html": content_html,
                "thumbnail": thumbnail,
                "published_at": _parse_date_to_iso(pub_raw),
            }
        )

    return results
