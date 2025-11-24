import time
import os
import random
import requests
import urllib3
import json
import threading
import requests
from typing import List
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
import time
import re
import warnings
from urllib.parse import urlparse, unquote,urljoin
from requests.exceptions import SSLError, ConnectionError, ReadTimeout, RequestException

warnings.filterwarnings("ignore", category=DeprecationWarning)
session = requests.Session()
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

#全局config控制区
BASE = "https://odd.lzacg.one"
ARIA2_RPC = "http://localhost:6800/jsonrpc"
ARIA2_TOKEN = None  # 如果启用 token, 设置为 "token:yourtoken"
MIN_INTERVAL = 3.0   # 每次请求之间至少间隔 3 秒（你可以调大，比如 5）
_last_request_ts = 0.0
LOCAL_ROOT = r"C:\download"


#Aria2下载区

def aria2_add_uri(url: str, out_filename: str | None = None, dirpath: str | None = None, timeout=10) -> dict:
    headers = {"Content-Type": "application/json"}
    params = [ [url] ]  # list of URIs
    options = {}
    if out_filename:
        options['out'] = out_filename
    if dirpath:
        options['dir'] = dirpath

    method = "aria2.addUri"
    if ARIA2_TOKEN:
        params = [ARIA2_TOKEN] + params + [options]
    else:
        params = params + [options]

    payload = {
        "jsonrpc": "2.0",
        "id": "push-1",
        "method": method,
        "params": params
    }
    try:
        r = requests.post(ARIA2_RPC, data=json.dumps(payload), headers=headers, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        return {"error": str(e)}

def push_url_async(url: str, out_filename: str | None = None, dirpath: str | None = None):
    def _worker():
        res = aria2_add_uri(url, out_filename=out_filename, dirpath=dirpath)
        print("aria2 push result:", res)
    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    # 主脚本立即返回，不等待下载完成

#保存路径映射区

def remote_dir_to_local_dir(remote_dir: str) -> str:
    """
    把 AList 的远程目录路径（例如 "/[会社]Nitro+/君与彼女与彼女之恋/官方中文"）
    映射成本地目录（例如 "C:\\download\\[会社]Nitro+\\君与彼女与彼女之恋\\官方中文"）
    """
    # 去掉前导斜杠
    rel = remote_dir.lstrip("/")

    # 拆成每一层目录
    parts = rel.split("/") if rel else []

    # 过滤 Windows 不允许的字符： <>:"/\|?*
    safe_parts = []
    for p in parts:
        safe = re.sub(r'[<>:"/\\|?*]', "_", p)
        safe_parts.append(safe)

    # 拼到本地根目录下
    return os.path.join(LOCAL_ROOT, *safe_parts)

#限速和流量控制

def _throttle():
    """简单的全局限速：两次请求之间至少间隔 MIN_INTERVAL 秒"""
    global _last_request_ts
    now = time.time()
    delta = now - _last_request_ts
    if delta < MIN_INTERVAL:
        time.sleep(MIN_INTERVAL - delta)
    _last_request_ts = time.time()

def alist_post(path: str, payload: dict, max_retries: int = 5):
    """
    统一的 POST 请求函数：
    - 每次请求前限速（_throttle）
    - 出错后重试 + 指数退避 + 随机抖动
    """
    url = BASE + path

    for attempt in range(1, max_retries + 1):
        _throttle()
        try:
            resp = session.post(url, json=payload, timeout=10, verify=False)
            resp.raise_for_status()
            return resp
        except (SSLError, ConnectionError, ReadTimeout, RequestException) as e:
            # 最后一次就不再重试，直接抛出去
            if attempt == max_retries:
                print(f"[!] 请求失败（已重试 {max_retries} 次）: {e}")
                raise

            # 指数退避 + 一点随机抖动，避免节奏太规律被风控
            sleep_sec = (2 ** attempt) + random.uniform(0, 1.0)
            print(f"[!] 请求出错: {e}，{sleep_sec:.1f}s 后重试（第 {attempt} 次）")
            time.sleep(sleep_sec)

def alist_list_dir(path: str):
    payload = {
        "path": path,
        "password": "",
        "page": 1,
        "per_page": 0,
        "refresh": False,
    }
    resp = alist_post("/api/fs/list", payload)
    data = resp.json()
    if data.get("code") != 200:
        raise RuntimeError(f"AList list error: {data}")
    return data["data"]["content"]

#OSS爬虫

def get_driver(headless=True):
    options = Options()
    # 默认使用 headless 模式，不会弹出可见的 Chrome 窗口
    if headless:
        # 尝试使用新版 headless 选项，兼容性更好
        try:
            options.add_argument("--headless=new")
        except Exception:
            options.add_argument("--headless")

    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--window-size=1920,1080")
    options.add_argument("user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

    # 禁用图片以节省带宽和资源
    prefs = {
        "profile.managed_default_content_settings.images": 2,
        "profile.default_content_setting_values.images": 2,
    }
    options.add_experimental_option("prefs", prefs)

    return webdriver.Chrome(options=options)



# ① 获取 OSS[分流] 按钮链接
def get_oss_link(post_id, driver):
    url = f"https://lzacg.cc/{post_id}"
    driver.get(url)
    time.sleep(3)

    try:
        # 直接通过 class 精确选择，不依赖文本
        btn = driver.find_element(
            By.CSS_SELECTOR, "a.wp-block-button__link.wp-element-button"
        )

        href = btn.get_attribute("href")
        print(f"[+] 找到 OSS 链接: {href}")
        return href
    except Exception:
        print("[-] 未找到 OSS 按钮")
        return None


#爬虫
def alist_get_file_url(path: str) -> str:
    payload = {
        "path": path,
        "password": "",
    }
    resp = alist_post("/api/fs/get", payload)
    data = resp.json()
    if data.get("code") != 200:
        raise RuntimeError(f"AList get error: {data}")

    file_data = data["data"]
    if "raw_url" in file_data:
        return file_data["raw_url"]
    elif "url" in file_data:
        return file_data["url"]
    else:
        from urllib.parse import quote
        encoded = quote(path)
        return f"{BASE}/d{encoded}"


def print_tree(path: str, indent: str = ""):
    time.sleep(1)  # 轻微延时
    try:
        items = alist_list_dir(path)
    except Exception as e:
        print(f"{indent}[!] 列目录失败 {path}: {e}")
        return

    for item in items:
        name = item.get("name")
        is_dir = item.get("is_dir") or item.get("type") == 1

        if path == "/":
            sub_path = "/" + name
        else:
            sub_path = path.rstrip("/") + "/" + name

        if is_dir:
            print(f"{indent}[D] {name}")
            print_tree(sub_path, indent + "    ")
            continue

        print(f"{indent}[F] {name}")
        # 这里示例只对 .rar/.txt 调 get，如果你想全部文件都获取直链，把 if 去掉
        if not name.lower().endswith((".rar", ".txt")):
            continue

        try:
            real_url = alist_get_file_url(sub_path)
            # path 是当前文件所在的远程目录，例如 "/[会社]Nitro+/君与彼女与彼女之恋/官方中文"
            local_dir = remote_dir_to_local_dir(path)

            # 确保本地目录存在
            os.makedirs(local_dir, exist_ok=True)

            # 尝试从 item 中获取文件大小（字节），若无则为 None
            size_bytes = item.get("size") or item.get("bytes") or None

            # 把本地目录传给 aria2（异步推送）
            push_url_async(real_url, out_filename=name, dirpath=local_dir, size_bytes=size_bytes)
            print(f"{indent}    本地保存目录: {local_dir}")
        except Exception as e:
            print(f"{indent}    [!] 获取直链或推送 aria2 失败: {e}")



    
#主程序

if __name__ == "__main__":
    post_id = 4000  # 测试 ID
    driver = get_driver(headless=True)
    try:
        oss_url = get_oss_link(post_id, driver)
        if not oss_url:
            print("[-] 没拿到 OSS 链接")
        else:
            # 1) 解析 URL，拿出 path 部分
            parsed = urlparse(oss_url)
            # 2) 把 %E4%BC%9A%E7%A4%BE 这种解码成正常字符
            root_path = unquote(parsed.path)
            print(f"Root path: {root_path}\n")
            print_tree(root_path)
    finally:
        driver.quit()

