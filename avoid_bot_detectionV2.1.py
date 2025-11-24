
import os
from urllib.parse import unquote
import threading
import time
import re
from urllib.parse import urljoin
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
try:
    from webdriver_manager.chrome import ChromeDriverManager
except Exception:
    ChromeDriverManager = None
import subprocess


def get_driver():
    options = Options()
    options.add_argument("--headless")  # 无界面模式
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--window-size=1920,1080")
    options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    )

    # 禁用图片加载，加快页面速度，避免图太多拖慢加载
    prefs = {
        "profile.managed_default_content_settings.images": 2
    }
    options.add_experimental_option("prefs", prefs)

    # Prefer webdriver-manager to avoid Selenium/ChromeDriver mismatches
    if ChromeDriverManager is not None:
        try:
            driver = webdriver.Chrome(ChromeDriverManager().install(), options=options)
            return driver
        except Exception:
            # fallback to default constructor which may use Selenium Manager
            pass

    driver = webdriver.Chrome(options=options)
    return driver


def get_oss_link(post_id: int, retry: bool = True, driver: webdriver.Chrome | None = None) -> str | None:
    """
    获取帖子页中的 OSS[分流] 链接。
    优先尝试使用更精确的 CSS 选择器（从 `downloader_0.1.PY` 借鉴），支持传入 driver 以复用。
    """
    url = f"https://lzacg.cc/{post_id}"
    print(f"[+] 请求帖子页: {url}")
    own_driver = False
    if driver is None:
        driver = get_driver()
        own_driver = True
    try:
        driver.get(url)
        time.sleep(2)

        # 优先尝试更精确的 selector（借鉴 downloader_0.1）
        try:
            btn = driver.find_element(By.CSS_SELECTOR, "a.wp-block-button__link.wp-element-button")
            href = btn.get_attribute("href")
            if href:
                print(f"[+] 通过精确选择器找到 OSS 链接: {href}")
                return href
        except Exception:
            # 若未命中精确选择器，回退到原有更宽松的查找策略
            pass

        # 先快速检查是否 404（避免在 404 页面上傻等很久）
        time.sleep(0.5)
        page_source = driver.page_source
        if "404，您请求的文件不存在!" in page_source or "<h3>404" in page_source:
            print(f"[404] 帖子 {post_id} 不存在（404错误）")
            return "404"

        # 显式等待 OSS[分流] 链接出现，而不是固定 sleep
        oss_href = None
        try:
            WebDriverWait(driver, 30).until(
                lambda d: any(
                    "OSS[分流]" in (a.text or "").strip()
                    for a in d.find_elements(By.TAG_NAME, "a")
                )
            )
            links = driver.find_elements(By.TAG_NAME, "a")
            for a in links:
                text = (a.text or "").strip()
                if "OSS[分流]" in text:
                    oss_href = a.get_attribute("href")
                    break
        except Exception:
            pass

        if oss_href:
            print(f"[+] 找到 OSS[分流] 链接: {oss_href}")
            return oss_href

        # 保存页面源码和 anchors 供离线分析
        try:
            os.makedirs("log", exist_ok=True)
            src_path = os.path.join("log", f"{post_id}_page_source.html")
            with open(src_path, "w", encoding="utf-8") as sf:
                sf.write(driver.page_source)

            anchors_path = os.path.join("log", f"{post_id}_anchors.txt")
            with open(anchors_path, "w", encoding="utf-8") as af:
                for a in driver.find_elements(By.TAG_NAME, "a"):
                    text = (a.text or "").strip()
                    href = a.get_attribute("href") or ""
                    rel = a.get_attribute("rel") or ""
                    cls = a.get_attribute("class") or ""
                    af.write(f"TEXT: {text}\nHREF: {href}\nREL: {rel}\nCLASS: {cls}\n---\n")
            print(f"[-] 未找到 OSS[分流]，已保存页面源码到: {src_path} 和 a 列表到: {anchors_path}")
        except Exception:
            pass

        # 源码正则回退
        try:
            page_src = driver.page_source
            m = re.search(
                r'<a[^>]*rel=["\']noreferrer noopener["\'][^>]*href=["\']([^"\']+)["\'][^>]*>\s*OSS\[分流\]\s*</a>',
                page_src,
                flags=re.IGNORECASE | re.DOTALL,
            )
            if m:
                oss_href = m.group(1)
                print(f"[+] 在源码中回退找到 OSS[分流] 链接: {oss_href}")
                return oss_href
        except Exception:
            pass

        if retry:
            print(f"[-] 帖子 {post_id} 未找到 OSS[分流]，等待60秒后重试...")
            if own_driver:
                driver.quit()
            time.sleep(60)
            return get_oss_link(post_id, retry=False)
        else:
            print(f"[-] 帖子 {post_id} 重试后仍未找到 OSS[分流]，放弃")
            return None
    finally:
        if own_driver:
            driver.quit()


def get_rar_and_txt_links_from_oss(oss_url: str, wait_time: float = 10.0) -> list:
    print(f"[+] 请求 OSS 页面: {oss_url}")
    driver = get_driver()
    try:
        # 采用递归遍历逻辑（借鉴 downloader_0.1），尽量复用同一 driver，减少频繁创建进程
        def _extract_file_links_from_page(page_source: str, base_url: str = "") -> list:
            results = re.findall(r'https?://[^"\']+\.(?:rar|zip|txt)', page_source, flags=re.I)
            rels = re.findall(r'href=["\']([^"\']+\.(?:rar|zip|txt))["\']', page_source, flags=re.I)
            for r in rels:
                results.append(urljoin(base_url, r))
            # 去重并返回
            seen = []
            for r in results:
                if r not in seen:
                    seen.append(r)
            return seen

        def traverse_for_files(start_url: str, driver: webdriver.Chrome, max_depth: int = 6) -> list:
            found = []
            visited = set()

            def _walk(url: str, depth: int):
                if depth > max_depth:
                    return
                if url in visited:
                    return
                visited.add(url)

                try:
                    driver.get(url)
                    time.sleep(2)
                except Exception as e:
                    print(f"[-] 无法打开 {url}: {e}")
                    return

                page = driver.page_source
                files = _extract_file_links_from_page(page, base_url=url)
                if files:
                    print(f"[+] 在 {url} 找到文件链接: {files}")
                    found.extend(files)
                    return

                try:
                    elems = driver.find_elements(By.CSS_SELECTOR, "a[class*='list-item']")
                except Exception:
                    elems = []

                if not elems:
                    elems = driver.find_elements(By.CSS_SELECTOR, "a")
                    elems = [e for e in elems if e.get_attribute("href")]

                for e in elems:
                    href = e.get_attribute("href")
                    if not href:
                        continue
                    if href.startswith("javascript:"):
                        continue
                    if re.search(r'\.(?:rar|zip|txt)$', href, flags=re.I):
                        found.append(href)
                        print(f"[+] 直接找到文件链接: {href}")
                        return

                    _walk(href, depth + 1)
                    if found:
                        return

            _walk(start_url, 0)
            return found

        # 等待页面有 a 标签或超时
        total_wait = 0
        while total_wait < wait_time:
            driver.get(oss_url)
            time.sleep(1)
            total_wait += 1
            if len(driver.find_elements(By.TAG_NAME, "a")) > 0:
                break

        result = set()
        files = traverse_for_files(oss_url, driver, max_depth=6)
        for f in files:
            if f.lower().endswith('.txt'):
                result.add(f)
            elif f.lower().endswith('.rar') or f.lower().endswith('.zip'):
                result.add(f)

        # 最后在源码补偿查找
        for m in re.findall(r'<a[^>]+href=["\'](https?://[^"\']+\.rar[^"\']*)["\'][^>]*>(下载)</a>', driver.page_source, flags=re.IGNORECASE):
            result.add(m[0])

        if result:
            print("[+] 找到如下真实下载链接：")
            for link in result:
                print(unquote(link))
        else:
            print("[-] 未能从 OSS 页面中解析出 .rar 或 .txt 下载链接")
        return list(result)
    finally:
        driver.quit()


ARIA2C_PATH = r"C:\aria2\resources\app\aria2\win32\x64\aria2c.exe"


def download_with_aria2c(
    txt_path: str, download_dir: str, referer: str | None = None, post_id: int | None = None
) -> dict:
    def run_once():
        cmd = [
            ARIA2C_PATH,
            "-i",
            txt_path,
            "-d",
            download_dir,
            "-x",
            "8",  # 稍微降低并发，减小被限流概率
            "-s",
            "8",
            "-k",
            "1M",
            "-c",
            "--user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36",
        ]
        if referer:
            cmd.append(f"--referer={referer}")

        print(f"[✓] 调用 aria2c 下载，命令: {' '.join(cmd)}")
        result = subprocess.run(cmd, capture_output=True, text=True)
        output = (result.stdout or "") + (result.stderr or "")

        # 按帖子 ID 保存 aria2c 输出日志，方便排查哪条链接出问题
        if post_id is not None:
            os.makedirs("log", exist_ok=True)
            log_file = os.path.join("log", f"aria2_post_{post_id}.log")
            with open(log_file, "w", encoding="utf-8") as lf:
                lf.write(output)

        if "(ERR):ERROR OCCURRED" in output:
            print("[!] aria2c 输出检测到 (ERR):ERROR OCCURRED")
            return False, output
        if result.returncode == 0:
            print("[✓] aria2c 下载完成")
            return True, output
        else:
            print(f"[!] aria2c 下载返回错误代码: {result.returncode}")
            return False, output

    for attempt in range(1, 6):
        try:
            success, output = run_once()
            if success:
                return {
                    "success": True,
                    "download_dir": download_dir,
                    "output": output,
                }
            else:
                print(f"[!] aria2c 下载失败，正在重试({attempt}/5)...")
                time.sleep(2)
        except Exception as e:
            print(f"[!] 调用 aria2c 出错: {e}")
            time.sleep(2)
    return {
        "success": False,
        "error": "aria2c 多次失败，含 (ERR):ERROR OCCURRED",
    }


def calc_save_dir(links: list, save_root: str) -> str:
    """根据链接列表计算保存目录（取第一条链接路径作为目录结构）"""
    first_url_path = unquote("/".join(links[0].split("/")[3:-1]))
    return os.path.join(save_root, first_url_path)


def scan_page(post_id: int, oss_wait_time=30.0):
    """第一阶段：扫描页面并分类"""
    oss_link = get_oss_link(post_id)

    # 404错误情况
    if oss_link == "404":
        return {
            "post_id": post_id,
            "status": "not_found",
            "msg": f"/{post_id} 404",
        }

    # 无OSS情况
    if not oss_link:
        return {
            "post_id": post_id,
            "status": "no_oss",
            "msg": f"/{post_id} 无OSS",
        }

    # 有OSS的情况，获取下载链接
    links = get_rar_and_txt_links_from_oss(oss_link, wait_time=oss_wait_time)
    if not links:
        return {
            "post_id": post_id,
            "status": "no_oss",
            "msg": f"/{post_id} 无OSS",
        }

    return {
        "post_id": post_id,
        "status": "has_oss",
        "msg": f"/{post_id} 有OSS",
        "links": links,
        "oss_link": oss_link,
    }


def crawl_single(post_id: int, links: list, oss_link: str | None = None):
    """第二阶段：下载OSS内容"""
    print(f"[✓] 帖子 {post_id} 的真实下载链接如下：")
    for link in links:
        print(unquote(link))

    save_root = r"\Sayanas\galsafe\download"

    # 先检查是否已经下载过（根据 rar 文件数量和总大小判断）
    rar_links = [l for l in links if l.lower().endswith(".rar")]
    if rar_links:
        save_dir = calc_save_dir(rar_links, save_root)
        download_dir = os.path.join(save_dir, "downloads")
        os.makedirs(download_dir, exist_ok=True)
        rar_files = [f for f in os.listdir(download_dir) if f.lower().endswith(".rar")]
        total_size = (
            sum(os.path.getsize(os.path.join(download_dir, f)) for f in rar_files)
            if rar_files
            else 0
        )
        if len(rar_files) >= len(rar_links) and total_size > 50 * 1024 * 1024:
            print(
                f"[✓] 目标目录已存在 {len(rar_files)} 个 rar 文件，总大小{total_size/1024/1024:.1f}MB，跳过下载。"
            )
            return {
                "post_id": post_id,
                "status": "already_downloaded",
                "msg": f"/{post_id} 目标目录已存在全部 rar 文件且大于50MB，跳过下载",
            }

    if links:
        save_dir = calc_save_dir(links, save_root)
        os.makedirs(save_dir, exist_ok=True)
        save_path = os.path.join(save_dir, "first_url_path.txt")
        with open(save_path, "w", encoding="utf-8") as f:
            for dlink in links:
                f.write(dlink + "\n")
        print(f"[✓] 已保存所有 rar 链接到: {save_path}")

        download_dir = os.path.join(save_dir, "downloads")
        os.makedirs(download_dir, exist_ok=True)

        result = download_with_aria2c(
            save_path, download_dir, referer=oss_link, post_id=post_id
        )
        if result.get("success"):
            return {
                "post_id": post_id,
                "status": "success",
                "msg": f"/{post_id} 有页面、有OSS、有链接，下载完成",
                "download_dir": download_dir,
            }
        else:
            error_path = os.path.join(os.getcwd(), "log", "error.txt")
            os.makedirs(os.path.dirname(error_path), exist_ok=True)
            with open(error_path, "a", encoding="utf-8") as ef:
                ef.write(f"postid: {post_id}, links: {links}\n")
            print(f"[!] 多次重试失败，已记录到 error.txt: postid={post_id}")
            return {
                "post_id": post_id,
                "status": "download_fail",
                "msg": f"/{post_id} 下载失败: {result.get('error', '未知错误')}",
            }

    return {
        "post_id": post_id,
        "status": "no_download_links",
        "msg": f"/{post_id} 有页面，有OSS，但未获取到 rar 链接",
    }


def scan_and_classify_range(start_id: int, end_id: int):
    """第一阶段：扫描所有页面并分类"""
    not_found_ids = []  # 404错误
    no_oss_ids = []  # 无OSS
    has_oss_data = {}  # 有OSS

    print(f"\n[*] 开始第一阶段：扫描页面（共 {end_id - start_id + 1} 个）...")

    for post_id in range(start_id, end_id + 1):
        try:
            res = scan_page(post_id, oss_wait_time=30.0)
            if res["status"] == "not_found":
                not_found_ids.append(post_id)
                print(f"[404] {res['msg']}")
            elif res["status"] == "no_oss":
                no_oss_ids.append(post_id)
                print(f"[--] {res['msg']}")
            elif res["status"] == "has_oss":
                has_oss_data[post_id] = {
                    "links": res.get("links"),
                    "oss_link": res.get("oss_link"),
                }
                print(f"[++] {res['msg']}")
            time.sleep(2)
        except Exception as e:
            not_found_ids.append(post_id)
            print(f"[!] 处理帖子 {post_id} 时出错: {e}")
            time.sleep(2)

    return not_found_ids, no_oss_ids, has_oss_data
def parse_range_input(range_str):
    if "-" in range_str:
        start, end = range_str.split("-")
        return int(start), int(end)
    else:
        n = int(range_str)
        return n, n


if __name__ == "__main__":
    print("=" * 50)
    print("网页爬虫 - 简化模式：即时下载 (保留前5项功能)")
    print("=" * 50)
    while True:
        try:
            range_input = input(
                "\n请输入要爬取的帖子 ID 或范围 (例如: 74 或 74-100): "
            ).strip()
            if not range_input:
                print("[-] 输入不能为空，请重新输入")
                continue
            start_id, end_id = parse_range_input(range_input)
            if start_id > end_id:
                print("[-] 开始 ID 不能大于结束 ID，请重新输入")
                continue
            break
        except ValueError:
            print("[-] 输入格式错误，请输入数字或范围 (例如: 74 或 74-100)")

    print(f"\n[*] 开始处理帖子 {start_id} 到 {end_id}...\n")
    for post_id in range(start_id, end_id + 1):
        try:
            print(f"[>] 处理帖子 {post_id} ...")
            res = scan_page(post_id, oss_wait_time=30.0)
            if res["status"] == "not_found":
                print(f"[404] 帖子 {post_id} 不存在，跳过\n")
                continue
            if res["status"] == "no_oss":
                print(f"[-] 帖子 {post_id} 未找到 OSS[分流]，跳过\n")
                continue

            # 已获取到 OSS 并解析出下载链接，直接下载
            links = res.get("links") or []
            oss_link = res.get("oss_link")
            if links:
                crawl_single(post_id, links, oss_link=oss_link)
            else:
                print(f"[-] 帖子 {post_id} 虽有OSS但未解析到下载链接\n")

            time.sleep(2)
        except Exception as e:
            print(f"[!] 处理帖子 {post_id} 时出错: {e}\n")

    print("\n========== 运行完成 ==========")
    print("[✓] 所有请求已处理，详情请查看脚本输出和 log 文件（若有）。")
