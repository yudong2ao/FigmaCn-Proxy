from mitmproxy import http
import re

# 正则匹配 Figma 请求英文语言包的 URL
TARGET_URL = "https://kailous.github.io/figma-zh-CN-localized/lang/zh.json"
PATTERN = re.compile(r"^https://www\.figma\.com/webpack-artifacts/assets/figma_app(?:_beta|__rspack)?-[a-f0-9]+\.min\.en\.json(?:\.br)?$")

def request(flow: http.HTTPFlow) -> None:
    # 使用 pretty_url 兼容 ProxiFyre 等透明/SOCKS5 代理仅传目标 IP（如 Direct DNS 模式）的场景
    if PATTERN.match(flow.request.pretty_url):
        # 拦截该请求，并直接返回 HTTP 307 重定向到中文语言包地址
        flow.response = http.Response.make(
            307,
            b"",
            {"Location": TARGET_URL}
        )
