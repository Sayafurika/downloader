import os
from urllib.parse import unquote
import subprocess
import threading

import time
import re
from urllib.parse import urljoin
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By

def get_driver():
    options = Options()
    options.add_argument("--headless")  # 无界面模式
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--window-size=1920,1080")
    options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    )
    driver = webdriver.Chrome(options=options)
    return driver


def get_oss_link(post_id: int) -> str | None:
    """
    访问 https://lzacg.cc/[post_id] ，找到文本包含 'OSS[分流]' 的 a 标签，
    返回它的 href（指向 odd.lzacg.one 的那个中转链接）。
    """
    url = f"https://lzacg.cc/{post_id}"
    print(f"[+] 请求帖子页: {url}")
    driver = get_driver()
    try:
        driver.get(url)
        time.sleep(2)  # 等待页面加载
        links = driver.find_elements(By.TAG_NAME, "a")
        oss_href = None
        for a in links:
            text = a.text.strip()
            if "OSS[分流]" in text:
                oss_href = a.get_attribute("href")
                break
        if not oss_href:
            print(f"[-] 帖子 {post_id} 未找到 OSS[分流] 按钮")
            return None
        print(f"[+] 找到 OSS[分流] 链接: {oss_href}")
        return oss_href
    finally:
        driver.quit()


def get_rar_and_txt_links_from_oss(oss_url: str) -> list:
    """
    访问 OSS 中转页面，自动等待渲染，提取所有 .rar 和 .txt 链接。
    返回所有找到的链接列表。
    """
    print(f"[+] 请求 OSS 页面: {oss_url}")
    driver = get_driver()
    try:
        driver.get(oss_url)
        # 自动等待页面渲染，最多等待10秒
        for _ in range(20):
            time.sleep(2)
            if len(driver.find_elements(By.TAG_NAME, "a")) > 0:
                break
        final_url = driver.current_url
        links = driver.find_elements(By.TAG_NAME, "a")
        result = set()
        for a in links:
            href = a.get_attribute("href")
            if href:
                if ".rar" in href.lower() or ".txt" in href.lower():
                    result.add(urljoin(final_url, href))
        # 用正则在源码里找遗漏的
        for m in re.findall(r'"(https?://[^"]+\.(?:rar|txt)[^"]*)"', driver.page_source, flags=re.IGNORECASE):
            result.add(m)
        if result:
            print("[+] 找到如下 .rar/.txt 链接：")
            for link in result:
                print(link)
        else:
            print("[-] 未能从 OSS 页面中解析出 .rar 或 .txt 链接")
        return list(result)
    finally:
        driver.quit()


active_downloads = 0
active_downloads_lock = threading.Lock()
download_semaphore = threading.Semaphore(10)

def wait_for_download_slot(timeout=600):
    """等待直到有下载槽位可用，超时则直接返回。"""
    waited = 0
    interval = 2
    while True:
        if download_semaphore.acquire(timeout=interval):
            return True
        waited += interval
        if waited >= timeout:
            return False

def release_download_slot():
    download_semaphore.release()

def crawl_single(post_id: int):
    """只抓取一个指定 ID，用来测试（比如 10050）"""
    oss_link = get_oss_link(post_id)
    if not oss_link:
        return {
            'post_id': post_id,
            'status': 'no_page',
            'msg': f"/ {post_id} 没有该页面"
        }
    links = get_rar_and_txt_links_from_oss(oss_link)
    if not links:
        return {
            'post_id': post_id,
            'status': 'no_oss',
            'msg': f"/{post_id} 有页面，没有OSS"
        }

    print(f"[✓] 帖子 {post_id} 的下载链接如下：")
    for link in links:
        print(unquote(link))

    # 递归请求每个下载链接页面，提取所有文本为“下载”的a标签链接
    all_download_links = set()
    txt_contents = []
    for link in links:
        time.sleep(2)  # 缓解网页压力
        print(f"[+] 访问下载页面: {unquote(link)}")
        if link.lower().endswith('.txt'):
            driver = get_driver()
            try:
                driver.get(link)
                # 等待页面渲染
                for _ in range(20):
                    time.sleep(2)
                    # 检查是否有 code.language-txt
                    code_eles = driver.find_elements(By.CSS_SELECTOR, 'code.language-txt')
                    if code_eles:
                        break
                code_eles = driver.find_elements(By.CSS_SELECTOR, 'code.language-txt')
                for code_ele in code_eles:
                    txt = code_ele.text.strip()
                    if txt:
                        txt_contents.append(txt)
                        print(f"[✓] 获取到txt内容: {txt[:30]}...")
            finally:
                driver.quit()
        else:
            driver = get_driver()
            try:
                driver.get(link)
                # 等待页面渲染
                for _ in range(20):
                    time.sleep(2)
                    if len(driver.find_elements(By.TAG_NAME, "a")) > 0:
                        break
                a_tags = driver.find_elements(By.TAG_NAME, "a")
                for a in a_tags:
                    text = a.text.strip()
                    href = a.get_attribute("href")
                    if href and text == "下载":
                        all_download_links.add(unquote(href))
            finally:
                driver.quit()
    # 保存txt内容到备注.txt
    if txt_contents and links:
        first_url_path = unquote('/'.join(links[0].split('/')[3:-1]))
        save_root = r'\\Sayanas\galsafe\download'
        save_dir = os.path.join(save_root, first_url_path)
        os.makedirs(save_dir, exist_ok=True)
        txt_path = os.path.join(save_dir, '备注.txt')
        with open(txt_path, 'w', encoding='utf-8') as f:
            for txt in txt_contents:
                f.write(txt + '\n')
        print(f"[✓] 已保存txt内容到: {txt_path}")

    # 组织保存路径
    # 以第一个链接的路径为准，解码后作为保存目录
    if links:
        first_url_path = unquote('/'.join(links[0].split('/')[3:-1]))  # 去掉协议和域名，去掉最后的文件名
        # 保存到指定共享目录
        save_root = r'\\Sayanas\galsafe\download'
        save_dir = os.path.join(save_root, first_url_path)
        os.makedirs(save_dir, exist_ok=True)
        save_path = os.path.join(save_dir, 'first_url_path.txt')
        with open(save_path, 'w', encoding='utf-8') as f:
            for dlink in all_download_links:
                f.write(dlink + '\n')
        print(f"[✓] 已保存所有下载链接到: {save_path}")

        # 自动调用aria2c下载
        aria2c_path = r'C:\Program Files\aria2\resources\app\aria2\win32\x64\aria2c.exe'
        download_dir = os.path.join(save_dir, 'downloads')
        os.makedirs(download_dir, exist_ok=True)
        cmd = [
            aria2c_path,
            '-i', save_path,
            '-d', download_dir,
            '-x', '16',
            '-s', '16',
            '-k', '1M',
            '-c'
        ]
        print(f"[✓] 正在调用aria2c批量下载，命令如下：\n{' '.join(cmd)}")
        # 下载并发控制
        slot_acquired = wait_for_download_slot(timeout=600)
        if not slot_acquired:
            print(f"[!] 等待下载槽位超时，跳过本次下载: {post_id}")
            return {
                'post_id': post_id,
                'status': 'download_timeout',
                'msg': f"/{post_id} 等待下载槽位超时，跳过本次下载"
            }
        def run_download():
            global active_downloads
            with active_downloads_lock:
                active_downloads += 1
            try:
                result = subprocess.run(cmd, check=True, capture_output=True, text=True)
                # 统计下载成功/失败数
                success_count = 0
                fail_count = 0
                log_lines = result.stdout.splitlines() if result.stdout else []
                for line in log_lines:
                    if 'OK' in line:
                        success_count += 1
                    if 'ERROR' in line or 'Exception' in line:
                        fail_count += 1
                print(f"[✓] aria2c 下载完成，文件保存在: {download_dir}")
                return {
                    'post_id': post_id,
                    'status': 'success',
                    'msg': f"/{post_id} 有页面，有OSS、有链接，成功下载了{success_count}个文件 失败了{fail_count}个文件",
                    'success_count': success_count,
                    'fail_count': fail_count
                }
            except Exception as e:
                print(f"[!] aria2c 下载出错: {e}")
                return {
                    'post_id': post_id,
                    'status': 'download_fail',
                    'msg': f"/{post_id} 有页面，有OSS、有链接，但aria2c下载失败: {e}"
                }
            finally:
                with active_downloads_lock:
                    active_downloads -= 1
                release_download_slot()

        # 启动下载线程并等待其完成
        download_result = [None]
        def thread_target():
            download_result[0] = run_download()
        t = threading.Thread(target=thread_target)
        t.start()
        t.join()
        return download_result[0]
    return {
        'post_id': post_id,
        'status': 'no_download_links',
        'msg': f"/{post_id} 有页面，有OSS，但未获取到下载链接"
    }


def crawl_range(start_id: int = 0, end_id: int = 10200, delay: float = 2.0):
    """
    批量爬取一段 ID，注意要设置较大的 delay，避免给网站造成压力。
    """
    logs = []
    for post_id in range(start_id, end_id + 1):
        try:
            res = crawl_single(post_id)
            if res:
                logs.append(res['msg'])
            else:
                logs.append(f"/{post_id} 未知错误")
            time.sleep(2)
        except Exception as e:
            logs.append(f"[!] 处理帖子 {post_id} 时出错: {e}")
            time.sleep(2)
    return logs


if __name__ == "__main__":
    # 批量下载 1-500
    logs = crawl_range(74, 5000, delay=2.0)
    print("\n========== 运行日志 ==========")
    for log in logs:
        print(log)
