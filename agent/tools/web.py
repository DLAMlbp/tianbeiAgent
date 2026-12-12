"""网络工具：抓取网页内容。"""

import re
import ssl
import urllib.request
from html import unescape

import truststore

from agent.tools.registry import tool, truncate


@tool(
    name="fetch_url",
    description="抓取网页并返回纯文本内容，适合查阅技术文档、API 说明、报错解决方案。",
    parameters={
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "完整网址，以 http:// 或 https:// 开头"},
        },
        "required": ["url"],
    },
)
def fetch_url(url: str) -> str:
    if not url.startswith(("http://", "https://")):
        return "错误：网址必须以 http:// 或 https:// 开头"

    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    # 用 Windows 系统自带的证书库校验 HTTPS（和 openai 库的做法一致）
    ctx = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    with urllib.request.urlopen(req, timeout=20, context=ctx) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        html = resp.read().decode(charset, errors="replace")

    html = re.sub(r"(?is)<(script|style).*?</\1>", "", html)
    html = re.sub(r"(?i)<(br|/p|/div|/h\d|/li|/tr|/title)[^>]*>", "\n", html)
    text = unescape(re.sub(r"<[^>]+>", "", html))
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()

    return truncate(text, 15000)
