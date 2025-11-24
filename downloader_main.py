#downloader_main.py

import time
from urllib.parse import urlparse, unquote
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
import alist_client as ac  # 关键：整个模块导入，方便用 ac.START_ID / ac.END_ID 等


def get_driver(headless=True):
    options = Options()
    if headless:
        try:
            options.add_argument("--headless=new")
        except Exception:
            options.add_argument("--headless")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--window-size=1920,1080")
    options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )

    prefs = {
        "profile.managed_default_content_settings.images": 2,
        "profile.default_content_setting_values.images": 2,
    }
    options.add_experimental_option("prefs", prefs)

    return webdriver.Chrome(options=options)


def get_oss_link(post_id, driver):
    url = f"https://lzacg.cc/{post_id}"
    print(f"[>] 打开帖子页面: {url}")
    driver.get(url)
    time.sleep(3)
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


def main():
    # 先加载 AList/aria2 的配置
    ac.load_config()
    print(f"[i] BASE = {ac.BASE}")
    print(f"[i] ARIA2_RPC = {ac.ARIA2_RPC}")
    print(f"[i] LOCAL_ROOT = {ac.LOCAL_ROOT}")
    print(f"[i] START_ID = {ac.START_ID}, END_ID = {ac.END_ID}")

    driver = get_driver(headless=True)
    try:
        for post_id in range(ac.START_ID, ac.END_ID + 1):
            print("\n==============================")
            print(f"[>] 开始处理 post_id = {post_id}")
            print("==============================")

            try:
                oss_url = get_oss_link(post_id, driver)
                if not oss_url:
                    print(f"[!] post_id {post_id} 没找到 OSS 链接，跳过")
                    continue

                parsed = urlparse(oss_url)
                root_path = unquote(parsed.path).rstrip("/") or "/"

                print(f"[i] root_path: {root_path}")
                ac.save_tree(root_path)

            except Exception as e:
                print(f"[!] 处理 post_id {post_id} 失败: {e}")

            time.sleep(2)
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
