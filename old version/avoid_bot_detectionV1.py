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
        time.sleep(10)  # 等待页面加载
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


def get_rar_and_txt_links_from_oss(oss_url: str, wait_time: float = 10.0) -> list:
    """
    访问 OSS 中转页面，自动等待渲染，提取所有 .rar 和 .txt 链接。
    返回所有找到的链接列表。
    wait_time: 页面最大等待时间（秒）
    """
    print(f"[+] 请求 OSS 页面: {oss_url}")
    driver = get_driver()
    try:
        driver.get(oss_url)
        # 自动等待页面渲染，最多等待 wait_time 秒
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
            if href and ".rar" in href.lower():
                result.add(urljoin(final_url, href))
        # 用正则在源码里找遗漏的 rar
        for m in re.findall(r'"(https?://[^\"]+\.rar[^\"]*)"', driver.page_source, flags=re.IGNORECASE):
            result.add(m)
        if result:
            print("[+] 找到如下 .rar 链接：")
            for link in result:
                print(unquote(link))  # 打印时解码
        else:
            print("[-] 未能从 OSS 页面中解析出 .rar 链接")
        return list(result)  # 返回原始链接，不解码
    finally:
        driver.quit()


active_downloads = 0
active_downloads_lock = threading.Lock()
download_semaphore = threading.Semaphore(10)

# aria2c 路径
ARIA2C_PATH = r'C:\aria2\resources\app\aria2\win32\x64\aria2c.exe'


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
    """释放一个下载槽位"""
    download_semaphore.release()


def download_with_aria2c(txt_path: str, download_dir: str) -> dict:
    """
    使用 aria2c 直接下载文件
    """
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
    # 5次都失败，返回失败
    return {
        'success': False,
        'error': 'aria2c 多次失败，含 (ERR):ERROR OCCURRED'
    }


def crawl_single(post_id: int):
    """只抓取一个指定 ID，用来测试（比如 10050）"""
    oss_link = get_oss_link(post_id)
    if not oss_link:
        return {
            'post_id': post_id,
            'status': 'no_page',
            'msg': f"/ {post_id} 没有该页面"
        }
    # 增加等待时间，默认 10 秒
    links = get_rar_and_txt_links_from_oss(oss_link, wait_time=30.0)
    if not links:
        return {
            'post_id': post_id,
            'status': 'no_oss',
            'msg': f"/{post_id} 有页面，没有OSS"
        }

    print(f"[✓] 帖子 {post_id} 的 rar 链接如下：")
    for link in links:
        print(unquote(link))  # 打印时解码

    # 检查下载目录内是否已存在所有 rar 文件
    rar_links = [l for l in links if l.lower().endswith('.rar')]
    if rar_links:
        first_url_path = unquote('/'.join(rar_links[0].split('/')[3:-1]))
        save_root = r'\\Sayanas\\galsafe\\download'
        save_dir = os.path.join(save_root, first_url_path)
        os.makedirs(save_dir, exist_ok=True)
        download_dir = os.path.join(save_dir, 'downloads')
        os.makedirs(download_dir, exist_ok=True)
        rar_files = [f for f in os.listdir(download_dir) if f.lower().endswith('.rar')]
        if len(rar_files) >= len(rar_links):
            print(f"[✓] 目标目录已存在 {len(rar_files)} 个 rar 文件，跳过下载。")
            return {
                'post_id': post_id,
                'status': 'already_downloaded',
                'msg': f"/{post_id} 目标目录已存在全部 rar 文件，跳过下载"
            }

    # 组织保存路径
    if links:
        first_url_path = unquote('/'.join(links[0].split('/')[3:-1]))  # 去掉协议和域名，去掉最后的文件名
        save_root = r'\\Sayanas\\galsafe\\download'
        save_dir = os.path.join(save_root, first_url_path)
        os.makedirs(save_dir, exist_ok=True)
        save_path = os.path.join(save_dir, 'first_url_path.txt')
        with open(save_path, 'w', encoding='utf-8') as f:
            for dlink in links:
                f.write(dlink + '\n')
        print(f"[✓] 已保存所有 rar 链接到: {save_path}")

        # 等待下载槽位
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

        # 启动下载线程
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
                    # 记录到 error.txt
                    error_path = os.path.join(os.getcwd(), 'error.txt')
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


def parse_range_input(range_str):
    """解析形如 75-100 或 75 的输入"""
    if '-' in range_str:
        start, end = range_str.split('-')
        return int(start), int(end)
    else:
        n = int(range_str)
        return n, n


def extract_failed_post_ids(logs):
    """从日志中提取失败的 post_id"""
    failed_ids = set()
    for log in logs:
        # 匹配两种错误模式
        # 模式1: "/{post_id} 下载失败: aria2c 返回错误代码"
        if "下载失败: aria2c 返回错误代码" in log:
            try:
                post_id = int(log.split('/')[1].split(' ')[0])
                failed_ids.add(post_id)
            except (IndexError, ValueError):
                pass
        # 模式2: "处理帖子 {post_id} 时出错"
        elif "处理帖子" in log and "时出错" in log:
            try:
                parts = log.split("处理帖子 ")[1].split(" 时出错")[0]
                post_id = int(parts)
                failed_ids.add(post_id)
            except (IndexError, ValueError):
                pass
    return sorted(list(failed_ids))


def save_logs(logs, filename):
    """保存日志到文件"""
    file_path = os.path.join(os.getcwd(), filename)
    with open(file_path, "w", encoding="utf-8") as file:
        for log in logs:
            file.write(log + "\n")
    return file_path


if __name__ == "__main__":
    print("=" * 50)
    print("网页爬虫 - 交互式启动")
    print("=" * 50)
    
    # 交互式询问范围
    while True:
        try:
            range_input = input("\n请输入要爬取的帖子 ID 范围 (例如: 74 或 74-100): ").strip()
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
    print("\n========== 运行日志 ==========")
    for log in logs:
        print(log)
    log_filename = f"{start_id}_{end_id}_logs.txt"
    log_path = save_logs(logs, log_filename)
    print(f"\n[✓] 所有日志已保存到: {log_path}")
    print(f"[✓] 完成！所有下载链接已保存到对应文件夹")
