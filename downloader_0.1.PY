from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
import time
import re
from urllib.parse import urljoin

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
    options.add_argument("user-agent=Mozilla/5.0")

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

# ② 从 OSS 页面抓取 rar/zip
def _extract_file_links_from_page(page_source, base_url=""):
    # 匹配绝对链接中的 rar/zip/txt
    results = re.findall(r'https?://[^"\']+\.(?:rar|zip|txt)', page_source, flags=re.I)

    # 匹配相对链接（href="...rar" 等）
    rels = re.findall(r'href=["\']([^"\']+\.(?:rar|zip|txt))["\']', page_source, flags=re.I)
    for r in rels:
        results.append(urljoin(base_url, r))

    # 去重
    seen = []
    for r in results:
        if r not in seen:
            seen.append(r)

    return seen


def traverse_for_files(start_url, driver, max_depth=6):
    """递归遍历包含 class list-item 的链接，直到找到 rar/zip/txt 文件链接为止。
    使用 Selenium（headless）加载页面并解析。
    返回找到的文件链接列表（可能为空）。
    """
    found = []
    visited = set()

    def _walk(url, depth):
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

        # 先在页面中寻找文件链接
        files = _extract_file_links_from_page(page, base_url=url)
        if files:
            print(f"[+] 在 {url} 找到文件链接: {files}")
            found.extend(files)
            return

        # 查找可能的目录项（class 含 list-item）
        try:
            elems = driver.find_elements(By.CSS_SELECTOR, "a[class*='list-item']")
        except Exception:
            elems = []

        # 如果没有 list-item，也尝试根据 size 字段判断
        if not elems:
            # 检查是否页面存在多个 a.list-item 风格的链接（宽松匹配）
            elems = driver.find_elements(By.CSS_SELECTOR, "a")
            # 过滤出 href 不为空且看起来像目录的项
            elems = [e for e in elems if e.get_attribute("href")]

        # 如果有可遍历的链接，依次递归
        for e in elems:
            href = e.get_attribute("href")
            if not href:
                continue
            # 过滤跳转到外部站点的链接（可选）
            if href.startswith("javascript:"):
                continue
            # 简单判断：如果 href 不包含文件扩展名，则尝试进入
            if re.search(r'\.(?:rar|zip|txt)$', href, flags=re.I):
                found.append(href)
                print(f"[+] 直接找到文件链接: {href}")
                return

            # 否则认为是目录链接，递归
            _walk(href, depth + 1)
            if found:
                return

    _walk(start_url, 0)
    return found

if __name__ == "__main__":
    post_id = 4000  # 测试 ID

    driver = get_driver(headless=True)
    try:
        oss_url = get_oss_link(post_id, driver)
        if oss_url:
            # 递归遍历目录直到找到 .rar/.zip/.txt
            results = traverse_for_files(oss_url, driver, max_depth=6)
            if results:
                print("[+] 最终找到的文件：")
                for r in results:
                    print(r)
            else:
                print("[-] 没有找到 rar/zip/txt 文件")
    finally:
        driver.quit()
