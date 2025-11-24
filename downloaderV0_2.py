import os
import random
import urllib3
import json
import threading
import requests
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
import time
import re
import configparser
import warnings
from urllib.parse import urlparse, unquote
from requests.exceptions import SSLError, ConnectionError, ReadTimeout, RequestException

#警告控制区
session = requests.Session()
warnings.filterwarnings("ignore", category=DeprecationWarning)
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

#默认配置区
BASE = "https://odd.lzacg.one"
ARIA2_RPC = "http://localhost:6800/jsonrpc"
ARIA2_TOKEN = None
MIN_INTERVAL = 3.0
LOCAL_ROOT = r"C:\download"
_last_request_ts = 0.2
POST_ID = 4000
DIR_SIZE_THRESHOLD_MB = 50
START_ID = 10000
END_ID   = 10050

#载入config

def load_config():
    """
    从脚本同目录下的 config.ini 读取配置，覆盖全局默认值
    """
    global BASE, ARIA2_RPC, ARIA2_TOKEN, MIN_INTERVAL, LOCAL_ROOT, POST_ID,START_ID,END_ID

    base_dir = os.path.dirname(os.path.abspath(__file__))
    cfg_path = os.path.join(base_dir, "config.ini")

    if not os.path.exists(cfg_path):
        print(f"[!] 未找到配置文件 {cfg_path}，使用代码中的默认配置")
        return  # 这里返回，下面就不读配置了

    config = configparser.ConfigParser()
    config.read(cfg_path, encoding="utf-8")
    cfg = config["DEFAULT"]

    BASE = cfg.get("BASE", BASE).rstrip("/")
    ARIA2_RPC = cfg.get("ARIA2_RPC", ARIA2_RPC).rstrip("/")
    token_str = cfg.get("ARIA2_TOKEN", "").strip()
    ARIA2_TOKEN = token_str or None  # 为空就还是 None
    START_ID = cfg.getint("START_ID")
    END_ID = cfg.getint("END_ID")

    try:
        POST_ID = cfg.getint("POST_ID", POST_ID)
    except ValueError:
        print("[!] POST_ID 配置不是数字，继续使用默认值")

    try:
        MIN_INTERVAL = cfg.getfloat("MIN_INTERVAL", MIN_INTERVAL)
    except ValueError:
        print("[!] MIN_INTERVAL 配置不是数字，继续使用默认值")

    LOCAL_ROOT = cfg.get("LOCAL_ROOT", LOCAL_ROOT)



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

#目录检测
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

#限速和流量控制
def _throttle():
    """简单的全局限速：两次请求之间至少间隔 MIN_INTERVAL 秒"""
    global _last_request_ts
    now = time.time()
    delta = now - _last_request_ts
    if delta < MIN_INTERVAL:
        time.sleep(MIN_INTERVAL - delta)
    _last_request_ts = time.time()

#获取AList接口区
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

    # 粗略判断一下是不是 404 页面
    try:
        title = driver.title or ""
        body_text = driver.page_source or ""
    except Exception:
        title = ""
        body_text = ""

    text_for_check = (title + " " + body_text).lower()

    # 如果不像 404，再去找 OSS 按钮

    if ("404" in text_for_check) or ("not found" in text_for_check) or ("页面不存在" in text_for_check):
        print(f"[-] post_id {post_id} 无网页（疑似 404）")
        return None
    
    try:
        btn = driver.find_element(
            By.CSS_SELECTOR, "a.wp-block-button__link.wp-element-button"
        )
        href = btn.get_attribute("href")
        if href:
            print(f"[+] 找到 OSS 链接: {href}")
            return href
        else:
            print(f"[-] post_id {post_id} 页面存在，但按钮没有 href")
            return None
    except Exception:
        print(f"[-] post_id {post_id} 页面存在，但未找到 OSS 按钮")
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

#输出目录和推送

def save_tree(path: str, indent: str = ""):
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
            save_tree(sub_path, indent + "    ")
            continue

        print(f"{indent}[F] {name}")
        # 这里示例只对 .rar/.txt 调 get，如果你想全部文件都获取直链，把 if 去掉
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
            print(f"{indent}    本地保存目录: {local_dir}")
        except Exception as e:
            print(f"{indent}    [!] 获取直链或推送 aria2 失败: {e}")



    
#主程序
if __name__ == "__main__":
    load_config()  #加载配置
    driver = get_driver(headless=True) #加载浏览器功能
    try:
        for post_id in range(START_ID, END_ID + 1):
            print(f"\n==============================")
            print(f"[>] 开始处理 post_id = {post_id}")
            print(f"==============================")

            try:
                oss_url = get_oss_link(post_id, driver)
                if not oss_url:
                    print(f"[!] post_id {post_id} 没找到 OSS 链接，跳过")
                    continue

                # 从完整 URL 里提取 AList 路径
                parsed = urlparse(oss_url)
                root_path = unquote(parsed.path).rstrip("/") or "/"

                print(f"[i] root_path: {root_path}")
                save_tree(root_path)

            except Exception as e:
                # 防止某一个 ID 异常把整个循环搞崩
                print(f"[!] 处理 post_id {post_id} 失败: {e}")

            # 防止请求过快
            time.sleep(2)

    finally:
        driver.quit()


