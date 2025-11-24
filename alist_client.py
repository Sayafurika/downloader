# alist_client.py

import os
import random
import urllib3
import json
import threading
import requests
import time
import re
import configparser
import warnings
from requests.exceptions import SSLError, ConnectionError, ReadTimeout, RequestException

# ===== 警告控制区 =====
session = requests.Session()
warnings.filterwarnings("ignore", category=DeprecationWarning)
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

# ===== 默认配置区 =====
BASE = "https://odd.lzacg.one"
ARIA2_RPC = "http://localhost:6800/jsonrpc"
ARIA2_TOKEN = None          # 如果启用 token，则形如 "token:abc123"
MIN_INTERVAL = 3.0
LOCAL_ROOT = r"C:\download"
_last_request_ts = 0.2
POST_ID = 4000              # 目前主脚本用 START_ID/END_ID，POST_ID 可做单个 test 用
DIR_SIZE_THRESHOLD_MB = 50
START_ID = 10000
END_ID   = 10050


# ===== 载入 config.ini =====
def load_config():
    """
    从脚本同目录下的 config.ini 读取配置，覆盖全局默认值
    """
    global BASE, ARIA2_RPC, ARIA2_TOKEN, MIN_INTERVAL, LOCAL_ROOT
    global POST_ID, START_ID, END_ID

    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg_path = os.path.join(base_dir, "config.ini")

    if not os.path.exists(cfg_path):
        print(f"[!] 未找到配置文件 {cfg_path}，使用代码中的默认配置")
        return

    config = configparser.ConfigParser()
    config.read(cfg_path, encoding="utf-8")
    cfg = config["DEFAULT"]

    BASE = cfg.get("BASE", BASE).rstrip("/")
    ARIA2_RPC = cfg.get("ARIA2_RPC", ARIA2_RPC).rstrip("/")

    token_str = cfg.get("ARIA2_TOKEN", "").strip()
    ARIA2_TOKEN = token_str or None

    # 范围，如果配置里没写会抛错，你可以根据需要加默认值
    try:
        START_ID = cfg.getint("START_ID", START_ID)
        END_ID   = cfg.getint("END_ID", END_ID)
    except ValueError:
        print("[!] START_ID/END_ID 配置不是数字，继续使用默认值")

    try:
        POST_ID = cfg.getint("POST_ID", POST_ID)
    except ValueError:
        print("[!] POST_ID 配置不是数字，继续使用默认值")

    try:
        MIN_INTERVAL = cfg.getfloat("MIN_INTERVAL", MIN_INTERVAL)
    except ValueError:
        print("[!] MIN_INTERVAL 配置不是数字，继续使用默认值")

    LOCAL_ROOT = cfg.get("LOCAL_ROOT", LOCAL_ROOT)


# ===== Aria2 下载区 =====
def aria2_add_uri(
    url: str,
    out_filename: str | None = None,
    dirpath: str | None = None,
    timeout: int = 10,
) -> dict:
    headers = {"Content-Type": "application/json"}
    params = [[url]]
    options = {}
    if out_filename:
        options["out"] = out_filename
    if dirpath:
        options["dir"] = dirpath

    method = "aria2.addUri"
    if ARIA2_TOKEN:
        params = [ARIA2_TOKEN] + params + [options]
    else:
        params = params + [options]

    payload = {
        "jsonrpc": "2.0",
        "id": "push-1",
        "method": method,
        "params": params,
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


# ===== 保存路径映射区 =====
def remote_dir_to_local_dir(remote_dir: str) -> str:
    """
    把 AList 的远程目录路径（例如 "/[会社]Nitro+/君与彼女与彼女之恋/官方中文"）
    映射成本地目录（例如 "C:\\download\\[会社]Nitro+\\君与彼女与彼女之恋\\官方中文"）
    """
    rel = remote_dir.lstrip("/")
    parts = rel.split("/") if rel else []

    safe_parts = []
    for p in parts:
        # 过滤 Windows 不允许的字符： <>:"/\|?*
        safe = re.sub(r'[<>:"/\\|?*]', "_", p)
        safe_parts.append(safe)

    return os.path.join(LOCAL_ROOT, *safe_parts)


def get_dir_size_bytes(path: str) -> int:
    """计算目录总大小（字节），不存在则为 0"""
    if not os.path.isdir(path):
        return 0
    total = 0
    for root, dirs, files in os.walk(path):
        for fname in files:
            fp = os.path.join(root, fname)
            try:
                total += os.path.getsize(fp)
            except OSError:
                pass
    return total


# ===== 限速和流量控制 =====
def _throttle():
    """简单的全局限速：两次请求之间至少间隔 MIN_INTERVAL 秒"""
    global _last_request_ts
    now = time.time()
    delta = now - _last_request_ts
    if delta < MIN_INTERVAL:
        time.sleep(MIN_INTERVAL - delta)
    _last_request_ts = time.time()


# ===== 获取 AList 接口区 =====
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
            if attempt == max_retries:
                print(f"[!] 请求失败（已重试 {max_retries} 次）: {e}")
                raise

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


# ===== 输出目录和推送（原来的 print_tree / save_tree） =====
def save_tree(path: str, indent: str = ""):
    """递归遍历 AList 目录，打印树状结构，并把 .rar/.txt 推给 aria2 下载"""
    time.sleep(1)  # 轻微延时，防止过快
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
            save_tree(sub_path, indent + "    ")
            continue

        print(f"{indent}[F] {name}")

        if not name.lower().endswith((".rar", ".txt")):
            continue

        try:
            real_url = alist_get_file_url(sub_path)
            local_dir = remote_dir_to_local_dir(path)
            os.makedirs(local_dir, exist_ok=True)

            dir_size = get_dir_size_bytes(local_dir)
            if dir_size >= DIR_SIZE_THRESHOLD_MB * 1024 * 1024:
                print(f"{indent}    目录已超过 {DIR_SIZE_THRESHOLD_MB}MB，跳过整个目录: {local_dir}")
                continue
            push_url_async(real_url, out_filename=name, dirpath=local_dir)
            print(real_url)
            print(f"{indent}    本地保存目录: {local_dir}")
        except Exception as e:
            print(f"{indent}    [!] 获取直链或推送 aria2 失败: {e}")
