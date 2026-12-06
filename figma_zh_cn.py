from mitmproxy import http
import json
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request

# 正则匹配 Figma 请求英文语言包的 URL
TARGET_URL = "https://kailous.github.io/figma-zh-CN-localized/lang/zh.json"
PATTERN = re.compile(r"^https://www\.figma\.com/webpack-artifacts/assets/figma_app(?:_beta|__rspack)?-[a-f0-9]+\.min\.en\.json(?:\.br)?$")

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
LOCAL_JSON_PATH = os.path.join(BASE_DIR, "zh.json")
ETAG_PATH = os.path.join(BASE_DIR, "zh.json.etag")
LOCAL_PROXY_HOST = "127.0.0.1"
LOCAL_PROXY_PORT = 10808
UPDATE_INTERVAL_SEC = 12 * 3600

_cache_lock = threading.Lock()
_zh_bytes: bytes | None = None
_worker_started = False


def _is_valid_zh_json(raw: bytes) -> bool:
    """校验字节流是否为合法且非空的 Figma 语言包 JSON 字典。"""
    try:
        parsed = json.loads(raw.decode("utf-8"))
        return isinstance(parsed, dict) and len(parsed) > 1000
    except Exception:
        return False


def _load_local_cache() -> None:
    """启动时从本地 zh.json 预加载语言包到内存，避免请求路径磁盘 I/O。"""
    global _zh_bytes
    if not os.path.isfile(LOCAL_JSON_PATH):
        return
    try:
        with open(LOCAL_JSON_PATH, "rb") as f:
            raw = f.read()
        if _is_valid_zh_json(raw):
            with _cache_lock:
                _zh_bytes = raw
    except Exception:
        pass


def _is_local_proxy_open() -> bool:
    """快速探测本地 10808 代理端口是否处于监听状态。"""
    try:
        with socket.create_connection((LOCAL_PROXY_HOST, LOCAL_PROXY_PORT), timeout=0.5):
            return True
    except OSError:
        return False


def _read_etag() -> str:
    if not os.path.isfile(LOCAL_JSON_PATH) or not os.path.isfile(ETAG_PATH):
        return ""
    try:
        with open(ETAG_PATH, "r", encoding="utf-8") as f:
            return f.read().strip()
    except Exception:
        return ""


def _fetch_remote_zh_json(use_proxy: bool) -> tuple[bytes | None, str]:
    """拉取远程 zh.json；返回 (内容字节, 新ETag)。若返回 (None, '') 表示未更新或失败。"""
    headers = {"User-Agent": "Mozilla/5.0"}
    etag = _read_etag()
    if etag:
        headers["If-None-Match"] = etag

    req = urllib.request.Request(TARGET_URL, headers=headers)
    if use_proxy:
        proxy_url = f"http://{LOCAL_PROXY_HOST}:{LOCAL_PROXY_PORT}"
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url})
        )
    else:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    try:
        with opener.open(req, timeout=25) as resp:
            raw = resp.read()
            new_etag = resp.headers.get("ETag", "").strip()
            return raw, new_etag
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return None, ""
        raise


def _sync_once() -> None:
    """尝试后台静默更新本地 zh.json；失败时保留已有本地文件兜底。"""
    global _zh_bytes
    attempts = [True, False] if _is_local_proxy_open() else [False]
    for use_proxy in attempts:
        try:
            raw, new_etag = _fetch_remote_zh_json(use_proxy)
            if raw is None:
                return
            if not _is_valid_zh_json(raw):
                continue

            tmp_path = LOCAL_JSON_PATH + ".tmp"
            with open(tmp_path, "wb") as f:
                f.write(raw)
            os.replace(tmp_path, LOCAL_JSON_PATH)

            if new_etag:
                with open(ETAG_PATH, "w", encoding="utf-8") as f:
                    f.write(new_etag)

            with _cache_lock:
                _zh_bytes = raw
            return
        except Exception:
            continue


def _update_loop() -> None:
    """后台定期静默同步中文语言包，不阻塞主代理流程。"""
    time.sleep(5)
    while True:
        _sync_once()
        time.sleep(UPDATE_INTERVAL_SEC)


def load(loader) -> None:
    """mitmproxy 插件加载入口：预加载本地缓存并拉起后台更新线程。"""
    global _worker_started
    _load_local_cache()
    if not _worker_started:
        _worker_started = True
        t = threading.Thread(target=_update_loop, name="figma-zh-updater", daemon=True)
        t.start()


def request(flow: http.HTTPFlow) -> None:
    # 使用 pretty_url 兼容 ProxiFyre 等透明/SOCKS5 代理仅传目标 IP（如 Direct DNS 模式）的场景
    if not PATTERN.match(flow.request.pretty_url):
        return

    cors_headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, HEAD, OPTIONS",
        "Access-Control-Allow-Headers": "*",
    }

    if flow.request.method == "OPTIONS":
        flow.response = http.Response.make(204, b"", cors_headers)
        return

    with _cache_lock:
        data = _zh_bytes

    if data is not None:
        headers = {
            **cors_headers,
            "Content-Type": "application/json; charset=utf-8",
            "Cache-Control": "public, max-age=600",
        }
        body = b"" if flow.request.method == "HEAD" else data
        flow.response = http.Response.make(200, body, headers)
        return

    # 极端情况本地副本缺失时，回退至 307 重定向远程地址
    flow.response = http.Response.make(
        307,
        b"",
        {"Location": TARGET_URL},
    )


def response(flow: http.HTTPFlow) -> None:
    """移除 Alt-Svc 响应头，防止 Figma/Chromium 升级到 HTTP/3(QUIC/UDP) 绕过 TCP 代理。"""
    if flow.response is not None:
        flow.response.headers.pop("alt-svc", None)
