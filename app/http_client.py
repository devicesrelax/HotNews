import ssl
from typing import Optional
import httpx

from app.database import get_settings

# Use Windows OS Trusted Root Certificate Store so corporate/enterprise CAs trusted by Windows work seamlessly
_SYSTEM_SSL_CONTEXT = ssl.create_default_context()

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)


def create_async_client(timeout: float = 15.0, extra_headers: Optional[dict] = None) -> httpx.AsyncClient:
    """
    Create an httpx.AsyncClient honoring HotNews network/proxy settings:
    - 'auto': uses Windows / environment proxy settings (trust_env=True)
    - 'none': connects directly without environment proxy (trust_env=False)
    - 'custom': uses explicit proxy URL (supports http://user:pass@host:port)
    """
    settings = get_settings()
    proxy_mode = (settings.get("proxy_mode") or "auto").strip().lower()
    proxy_url = (settings.get("proxy_url") or "").strip()

    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml,application/rss+xml,application/json;q=0.9,*/*;q=0.8",
        "Accept-Language": "vi-VN,vi;q=0.9,en-US;q=0.8,en;q=0.7",
    }
    if extra_headers:
        headers.update(extra_headers)

    if proxy_mode == "none":
        return httpx.AsyncClient(
            follow_redirects=True,
            timeout=timeout,
            headers=headers,
            verify=_SYSTEM_SSL_CONTEXT,
            trust_env=False,
        )
    if proxy_mode == "custom" and proxy_url:
        return httpx.AsyncClient(
            follow_redirects=True,
            timeout=timeout,
            headers=headers,
            proxy=proxy_url,
            verify=_SYSTEM_SSL_CONTEXT,
            trust_env=False,
        )
    return httpx.AsyncClient(
        follow_redirects=True,
        timeout=timeout,
        headers=headers,
        verify=_SYSTEM_SSL_CONTEXT,
        trust_env=True,
    )


def format_network_error(exc: Exception) -> str:
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code == 407:
            return "Lỗi 407: Mạng yêu cầu xác thực Proxy. Hãy cấu hình Proxy trong Cài đặt."
        return f"HTTP {code}: {exc.response.reason_phrase}"
    msg = str(exc)
    if "407" in msg or "Proxy Authentication Required" in msg:
        return "Lỗi 407: Mạng yêu cầu xác thực Proxy. Hãy cấu hình Proxy trong Cài đặt."
    return msg[:220]
