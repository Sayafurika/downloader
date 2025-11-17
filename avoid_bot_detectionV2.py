import os
from urllib.parse import unquote
import threading
import time
import re
from urllib.parse import urljoin
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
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
    driver = webdriver.Chrome(options=options)
    return driver

def get_oss_link(post_id: int, retry: bool = True) -> str | None:
    url = f"https://lzacg.cc/{post_id}"
    print(f"[+] 请求帖子页: {url}")
    driver = get_driver()
    try:
        driver.get(url)
        time.sleep(10)
        
        # 检查是否是404页面
        page_source = driver.page_source
        if "404，您请求的文件不存在!" in page_source or "<h3>404" in page_source:
            print(f"[404] 帖子 {post_id} 不存在（404错误）")
            return "404"
        
        # 查找OSS[分流]按钮
        links = driver.find_elements(By.TAG_NAME, "a")
        oss_href = None
        for a in links:
            text = a.text.strip()
            if "OSS[分流]" in text:
                oss_href = a.get_attribute("href")
                break
        
        if oss_href:
            print(f"[+] 找到 OSS[分流] 链接: {oss_href}")
            return oss_href
        
        # 页面正常加载但无OSS，如果是第一次尝试，延迟60秒后重试
        if retry:
            print(f"[-] 帖子 {post_id} 未找到 OSS[分流]，等待60秒后重试...")
            driver.quit()
            time.sleep(60)
            return get_oss_link(post_id, retry=False)
        else:
            print(f"[-] 帖子 {post_id} 重试后仍未找到 OSS[分流]，放弃")
            return None
    finally:
        driver.quit()

def get_rar_and_txt_links_from_oss(oss_url: str, wait_time: float = 10.0) -> list:
    print(f"[+] 请求 OSS 页面: {oss_url}")
    driver = get_driver()
    try:
        driver.get(oss_url)
        total_wait = 0
        while total_wait < wait_time:
            time.sleep(2)
            total_wait += 2
            if len(driver.find_elements(By.TAG_NAME, "a")) > 0:
                break
        final_url = driver.current_url
        links = driver.find_elements(By.TAG_NAME, "a")
        result = set()
        for a in links:
            href = a.get_attribute("href")
            if not href:
                continue
            if href.lower().endswith('.txt'):
                # txt直接加入
                result.add(urljoin(final_url, href))
            elif href.lower().endswith('.rar'):
                # 进入新页面查找真实下载链接
                sub_driver = get_driver()
                try:
                    sub_driver.get(href)
                    # 最多等待10s
                    for _ in range(10):
                        time.sleep(1)
                        a_tags = sub_driver.find_elements(By.TAG_NAME, "a")
                        found = False
                        for sub_a in a_tags:
                            sub_href = sub_a.get_attribute("href")
                            sub_text = sub_a.text.strip()
                            sub_class = sub_a.get_attribute("class") or ""
                            if (sub_href and sub_text == "下载" and "hope-button" in sub_class):
                                result.add(sub_href)
                                found = True
                        if found:
                            break
                    # 若没找到下载按钮，降级用原href
                    if not found:
                        result.add(href)
                finally:
                    sub_driver.quit()
        # 用正则在源码里找遗漏的真实下载链接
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

active_downloads = 0
active_downloads_lock = threading.Lock()
download_semaphore = threading.Semaphore(10)

ARIA2C_PATH = r'C:\aria2\resources\app\aria2\win32\x64\aria2c.exe'

def wait_for_download_slot(timeout=600):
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

def download_with_aria2c(txt_path: str, download_dir: str) -> dict:
    def run_once():
        cmd = [
            ARIA2C_PATH,
            '-i', txt_path,
            '-d', download_dir,
            '-x', '16',
            '-s', '16',
            '-k', '1M',
            '-c'
        ]
        print(f"[✓] 调用 aria2c 下载，命令: {' '.join(cmd)}")
        result = subprocess.run(cmd, capture_output=True, text=True)
        output = (result.stdout or '') + (result.stderr or '')
        if "(ERR):ERROR OCCURRED" in output:
            print("[!] aria2c 输出检测到 (ERR):ERROR OCCURRED")
            return False, output
        if result.returncode == 0:
            print(f"[✓] aria2c 下载完成")
            return True, output
        else:
            print(f"[!] aria2c 下载返回错误代码: {result.returncode}")
            return False, output

    for attempt in range(1, 6):
        try:
            success, output = run_once()
            if success:
                return {
                    'success': True,
                    'download_dir': download_dir
                }
            else:
                print(f"[!] aria2c 下载失败，正在重试({attempt}/5)...")
                time.sleep(2)
        except Exception as e:
            print(f"[!] 调用 aria2c 出错: {e}")
            time.sleep(2)
    return {
        'success': False,
        'error': 'aria2c 多次失败，含 (ERR):ERROR OCCURRED'
    }

def scan_page(post_id: int, oss_wait_time=30.0):
    """第一阶段：扫描页面并分类"""
    oss_link = get_oss_link(post_id)
    
    # 404错误情况
    if oss_link == "404":
        return {
            'post_id': post_id,
            'status': 'not_found',
            'msg': f"/{post_id} 404"
        }
    
    # 无OSS情况
    if not oss_link:
        return {
            'post_id': post_id,
            'status': 'no_oss',
            'msg': f"/{post_id} 无OSS"
        }
    
    # 有OSS的情况，获取下载链接
    links = get_rar_and_txt_links_from_oss(oss_link, 
                                           wait_time=oss_wait_time)
    if not links:
        return {
            'post_id': post_id,
            'status': 'no_oss',
            'msg': f"/{post_id} 无OSS"
        }
    
    return {
        'post_id': post_id,
        'status': 'has_oss',
        'msg': f"/{post_id} 有OSS",
        'links': links,
        'oss_link': oss_link
    }

def crawl_single(post_id: int, links: list):
    """第二阶段：下载OSS内容"""
    print(f"[✓] 帖子 {post_id} 的真实下载链接如下：")
    for link in links:
        print(unquote(link))

    rar_links = [l for l in links if l.lower().endswith('.rar')]
    if rar_links:
        first_url_path = unquote('/'.join(rar_links[0].split('/')[3:-1]))
        save_root = r'\\Sayanas\\galsafe\\download'
        save_dir = os.path.join(save_root, first_url_path)
        os.makedirs(save_dir, exist_ok=True)
        download_dir = os.path.join(save_dir, 'downloads')
        os.makedirs(download_dir, exist_ok=True)
        rar_files = [f for f in os.listdir(download_dir) if f.lower().endswith('.rar')]
        # 检查数量和总大小
        total_size = sum(os.path.getsize(os.path.join(download_dir, f)) for f in rar_files) if rar_files else 0
        if len(rar_files) >= len(rar_links) and total_size > 50 * 1024 * 1024:
            print(f"[✓] 目标目录已存在 {len(rar_files)} 个 rar 文件，总大小{total_size/1024/1024:.1f}MB，跳过下载。")
            return {
                'post_id': post_id,
                'status': 'already_downloaded',
                'msg': f"/{post_id} 目标目录已存在全部 rar 文件且大于50MB，跳过下载"
            }

    if links:
        first_url_path = unquote('/'.join(links[0].split('/')[3:-1]))
        save_root = r'\\Sayanas\\galsafe\\download'
        save_dir = os.path.join(save_root, first_url_path)
        os.makedirs(save_dir, exist_ok=True)
        save_path = os.path.join(save_dir, 'first_url_path.txt')
        with open(save_path, 'w', encoding='utf-8') as f:
            for dlink in links:
                f.write(dlink + '\n')
        print(f"[✓] 已保存所有 rar 链接到: {save_path}")

        download_dir = os.path.join(save_dir, 'downloads')
        os.makedirs(download_dir, exist_ok=True)
        print(f"[+] 正在等待下载槽位...")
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
                result = download_with_aria2c(save_path, download_dir)
                if result['success']:
                    return {
                        'post_id': post_id,
                        'status': 'success',
                        'msg': f"/{post_id} 有页面、有OSS、有链接，下载完成",
                        'download_dir': download_dir
                    }
                else:
                    error_path = os.path.join(os.getcwd(), 'log', 'error.txt')
                    os.makedirs(os.path.dirname(error_path), exist_ok=True)
                    with open(error_path, 'a', encoding='utf-8') as ef:
                        ef.write(f"postid: {post_id}, links: {links}\n")
                    print(f"[!] 多次重试失败，已记录到 error.txt: postid={post_id}")
                    return {
                        'post_id': post_id,
                        'status': 'download_fail',
                        'msg': f"/{post_id} 下载失败: {result.get('error', '未知错误')}"
                    }
            finally:
                with active_downloads_lock:
                    active_downloads -= 1
                release_download_slot()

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
        'msg': f"/{post_id} 有页面，有OSS，但未获取到 rar 链接"
    }

def scan_and_classify_range(start_id: int, end_id: int):
    """第一阶段：扫描所有页面并分类"""
    not_found_ids = []    # 404错误
    no_oss_ids = []       # 无OSS
    has_oss_data = {}     # 有OSS
    
    print(f"\n[*] 开始第一阶段：扫描页面（共 {end_id - start_id + 1} 个）...")
    
    for post_id in range(start_id, end_id + 1):
        try:
            res = scan_page(post_id, oss_wait_time=30.0)
            if res['status'] == 'not_found':
                not_found_ids.append(post_id)
                print(f"[404] {res['msg']}")
            elif res['status'] == 'no_oss':
                no_oss_ids.append(post_id)
                print(f"[--] {res['msg']}")
            elif res['status'] == 'has_oss':
                has_oss_data[post_id] = {
                    'links': res.get('links'),
                    'oss_link': res.get('oss_link')
                }
                print(f"[++] {res['msg']}")
            time.sleep(2)
        except Exception as e:
            not_found_ids.append(post_id)
            print(f"[!] 处理帖子 {post_id} 时出错: {e}")
            time.sleep(2)
    
    return not_found_ids, no_oss_ids, has_oss_data


def save_classified_logs(start_id: int, end_id: int, not_found_ids,
                         no_oss_ids, has_oss_data):
    """保存分类日志到对应文件夹"""
    log_folder = f"{start_id}_{end_id}_log"
    os.makedirs(log_folder, exist_ok=True)
    
    # 保存404的ID
    not_found_file = os.path.join(log_folder, 'log_404.txt')
    with open(not_found_file, 'w', encoding='utf-8') as f:
        for post_id in not_found_ids:
            f.write(f"/{post_id} 404\n")
    print(f"[✓] 404日志已保存: {not_found_file}")
    
    # 保存无OSS的ID
    no_oss_file = os.path.join(log_folder, 'NoOSSpage.txt')
    with open(no_oss_file, 'w', encoding='utf-8') as f:
        for post_id in no_oss_ids:
            f.write(f"/{post_id} 无OSS\n")
    print(f"[✓] 无OSS日志已保存: {no_oss_file}")
    
    # 保存有OSS的ID （download_log.txt）
    download_log_file = os.path.join(log_folder, 'download_log.txt')
    with open(download_log_file, 'w', encoding='utf-8') as f:
        for post_id in has_oss_data.keys():
            f.write(f"/{post_id} 有OSS\n")
    print(f"[✓] 可下载日志已保存: {download_log_file}")
    
    return log_folder, has_oss_data


def crawl_range(start_id: int, end_id: int):
    """改进的爬虫流程：两阶段处理"""
    # 第一阶段：分类
    not_found_ids, no_oss_ids, has_oss_data = \
        scan_and_classify_range(start_id, end_id)
    
    # 保存分类日志
    log_folder, has_oss_data = save_classified_logs(
        start_id, end_id, not_found_ids, no_oss_ids, has_oss_data
    )
    
    # 第二阶段：只对有OSS的页面进行下载
    print(f"\n[*] 开始第二阶段：下载OSS内容（共 {len(has_oss_data)} 个）...")
    download_logs = []
    
    for post_id, data in has_oss_data.items():
        try:
            links = data['links']
            res = crawl_single(post_id, links)
            if res:
                download_logs.append(res['msg'])
                print(res['msg'])
            time.sleep(2)
        except Exception as e:
            error_msg = f"[!] 处理帖子 {post_id} 时出错: {e}"
            download_logs.append(error_msg)
            print(error_msg)
            time.sleep(2)
    
    # 保存下载日志到 download_log 文件夹
    download_log_folder = os.path.join(log_folder, 'download_log')
    os.makedirs(download_log_folder, exist_ok=True)
    
    download_result_file = os.path.join(download_log_folder,
                                        'download_result.txt')
    with open(download_result_file, 'w', encoding='utf-8') as f:
        for log in download_logs:
            f.write(log + '\n')
    print(f"[✓] 下载结果已保存: {download_result_file}")
    
    return download_logs


def parse_range_input(range_str):
    if '-' in range_str:
        start, end = range_str.split('-')
        return int(start), int(end)
    else:
        n = int(range_str)
        return n, n


def extract_failed_post_ids(logs):
    failed_ids = set()
    for log in logs:
        if "下载失败: aria2c 返回错误代码" in log:
            try:
                post_id = int(log.split('/')[1].split(' ')[0])
                failed_ids.add(post_id)
            except (IndexError, ValueError):
                pass
        elif "处理帖子" in log and "时出错" in log:
            try:
                parts = log.split("处理帖子 ")[1].split(" 时出错")[0]
                post_id = int(parts)
                failed_ids.add(post_id)
            except (IndexError, ValueError):
                pass
    return sorted(list(failed_ids))


def save_logs(logs, filename):
    os.makedirs('log', exist_ok=True)
    file_path = os.path.join('log', filename)
    with open(file_path, "w", encoding="utf-8") as file:
        for log in logs:
            file.write(log + "\n")
    return file_path


if __name__ == "__main__":
    print("=" * 50)
    print("网页爬虫 - 交互式启动（两阶段模式）")
    print("=" * 50)
    while True:
        try:
            range_input = input(
                "\n请输入要爬取的帖子 ID 范围 (例如: 74 或 74-100): "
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
    
    print(f"\n[*] 开始爬取帖子 {start_id} 到 {end_id}...")
    logs = crawl_range(start_id, end_id)
    
    print("\n========== 运行完成 ==========")
    print("日志已按以下结构保存：")
    print(f"  {start_id}_{end_id}_log/")
    print("    ├── log_404.txt (404错误的ID)")
    print("    ├── NoOSSpage.txt (无OSS的ID)")
    print("    ├── download_log.txt (有OSS的ID)")
    print("    └── download_log/")
    print("        └── download_result.txt (下载结果)")
    print("\n[✓] 完成！")


