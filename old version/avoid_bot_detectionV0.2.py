import os
from urllib.parse import unquote
import threading
import time
import re
from urllib.parse import urljoin
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
import aria2p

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
                print(unquote(link))  # 打印时解码
        else:
            print("[-] 未能从 OSS 页面中解析出 .rar 或 .txt 链接")
        return list(result)  # 返回原始链接，不解码
    finally:
        driver.quit()


active_downloads = 0
active_downloads_lock = threading.Lock()
download_semaphore = threading.Semaphore(10)

# aria2 RPC 配置
ARIA2_RPC_HOST = "localhost"
ARIA2_RPC_PORT = 6800
ARIA2_RPC_URL = f"http://{ARIA2_RPC_HOST}:{ARIA2_RPC_PORT}/jsonrpc"


def get_aria2_client():
    """创建 aria2 RPC 客户端"""
    return aria2p.Client(
        host="localhost",
        port=6800,
        timeout=30
    )


def add_downloads_via_rpc(download_links: list, download_dir: str) -> dict:
    """
    通过 aria2 RPC 接口添加下载任务
    返回添加的任务 GID 列表
    """
    try:
        client = get_aria2_client()
        added_gids = []
        
        options = {
            "dir": download_dir,
            "split": "16",
            "max-connection-per-server": "16",
            "min-split-size": "1M",
            "allow-overwrite": "true",
            "auto-file-renaming": "false"
        }
        
        print(f"[+] 通过 RPC 添加 {len(download_links)} 个下载任务...")
        for link in download_links:
            try:
                gid = client.add_uri([link], options=options)
                added_gids.append(gid)
                print(f"[✓] 已添加下载: {unquote(link)[:50]}... (GID: {gid})")
            except Exception as e:
                print(f"[-] 添加下载失败: {link} - {e}")
        
        return {
            "success": True,
            "added_gids": added_gids,
            "total_count": len(download_links),
            "success_count": len(added_gids)
        }
    except Exception as e:
        print(f"[!] RPC 客户端错误: {e}")
        print(f"[!] 请确保 aria2 daemon 已在 ws://localhost:6800/jsonrpc 上运行")
        return {
            "success": False,
            "error": str(e),
            "added_gids": []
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
    links = get_rar_and_txt_links_from_oss(oss_link)
    if not links:
        return {
            'post_id': post_id,
            'status': 'no_oss',
            'msg': f"/{post_id} 有页面，没有OSS"
        }

    print(f"[✓] 帖子 {post_id} 的下载链接如下：")
    for link in links:
        print(unquote(link))  # 打印时解码

    # 递归请求每个下载链接页面，提取所有文本为“下载”的a标签链接
    all_download_links = set()
    txt_contents = []
    for link in links:
        time.sleep(2)  # 缓解网页压力
        print(f"[+] 访问下载页面: {unquote(link)}")  # 打印时解码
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
    # 打印所有收集到的下载链接（解码显示，便于检查）
    if all_download_links:
        print("[调试] 收集到的所有下载链接（已解码显示）：")
        for dlink in all_download_links:
            print(unquote(dlink))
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

        # 通过 aria2 RPC 接口添加下载
        download_dir = os.path.join(save_dir, 'downloads')
        os.makedirs(download_dir, exist_ok=True)
        
        print(f"[✓] 正在通过 RPC 推送下载任务到 AriaNG...")
        rpc_result = add_downloads_via_rpc(list(all_download_links), download_dir)
        
        if not rpc_result['success']:
            print(f"[!] RPC 推送失败: {rpc_result.get('error', '未知错误')}")
            return {
                'post_id': post_id,
                'status': 'rpc_failed',
                'msg': f"/{post_id} 有页面、有OSS、有链接，但 RPC 推送失败"
            }
        
        if rpc_result['success_count'] == 0:
            return {
                'post_id': post_id,
                'status': 'no_gids',
                'msg': f"/{post_id} 有页面、有OSS、有链接，但未能添加任何下载任务"
            }
        
        print(f"[✓] 已向 aria2 添加 {rpc_result['success_count']}/{rpc_result['total_count']} 个下载任务")
        print(f"[✓] 文件将保存到: {download_dir}")
        print(f"[✓] 请在 AriaNG (localhost:6800/jsonrpc) 中查看下载进度")
        
        return {
            'post_id': post_id,
            'status': 'success',
            'msg': f"/{post_id} 成功添加了 {rpc_result['success_count']}/{rpc_result['total_count']} 个下载任务到 aria2",
            'success_count': rpc_result['success_count'],
            'fail_count': rpc_result['total_count'] - rpc_result['success_count'],
            'download_dir': download_dir,
            'gids': rpc_result['added_gids']
        }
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


import json
import requests

def push_links_to_aria2(txt_path, aria2_rpc_url="http://localhost:6800/jsonrpc", aria2_secret=""):
    """读取txt文件中的所有链接，逐条推送到aria2"""
    try:
        with open(txt_path, "r", encoding="utf-8") as f:
            urls = [line.strip() for line in f if line.strip()]
    except Exception as e:
        print(f"[!] 读取下载链接文件失败: {e}")
        return
    for url in urls:
        params = []
        if aria2_secret:
            params.append(f"token:{aria2_secret}")
        params.append([url])
        payload = {
            "jsonrpc": "2.0",
            "id": "add-download-from-txt",
            "method": "aria2.addUri",
            "params": params,
        }
        try:
            resp = requests.post(
                aria2_rpc_url,
                data=json.dumps(payload),
                headers={"Content-Type": "application/json"},
                timeout=30,
            )
            resp.raise_for_status()
            data = resp.json()
            if "error" in data:
                print(f"[!] aria2 返回错误: {data['error']}")
            else:
                print(f"[✓] 已推送到aria2: {url}")
        except Exception as e:
            print(f"[!] 推送到aria2失败: {e}")

def parse_range_input(range_str):
    """解析形如 75-100 或 75 的输入"""
    if '-' in range_str:
        start, end = range_str.split('-')
        return int(start), int(end)
    else:
        n = int(range_str)
        return n, n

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
    
    # 自动查找所有 first_url_path.txt 并推送
    print("\n[*] 正在推送下载链接到 aria2...")
    import glob
    pushed_count = 0
    for txt_path in glob.glob(r'\\Sayanas\galsafe\download\\**\\first_url_path.txt', recursive=True):
        print(f"[+] 推送 {txt_path} 到 aria2...")
        push_links_to_aria2(txt_path)
        pushed_count += 1
    
    if pushed_count == 0:
        print("[-] 未找到任何下载链接文件")
    else:
        print(f"\n[✓] 完成！已处理 {pushed_count} 个下载链接文件")
