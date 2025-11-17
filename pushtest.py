import json
from pathlib import Path

import requests


ARIA2_RPC_URL = "http://localhost:6800/jsonrpc"
ARIA2_SECRET = ""  # 如果有 rpc-secret=xxx，就填 "xxx"


def read_download_link_from_file(path: str) -> str:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"文件不存在: {p}")

    with p.open("r", encoding="utf-8") as f:
        for line in f:
            url = line.strip()
            if url:
                return url

    raise ValueError("文件中没有找到有效链接（非空行）。")


def add_uri_to_aria2(url: str):
    # JSON-RPC 参数
    params = []
    if ARIA2_SECRET:
        params.append(f"token:{ARIA2_SECRET}")
    params.append([url])  # 第一个参数是 URI 列表

    payload = {
        "jsonrpc": "2.0",
        "id": "add-download-from-txt",
        "method": "aria2.addUri",
        "params": params,
    }

    resp = requests.post(
        ARIA2_RPC_URL,
        data=json.dumps(payload),
        headers={"Content-Type": "application/json"},
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    if "error" in data:
        raise RuntimeError(f"aria2 返回错误: {data['error']}")
    return data.get("result")


def main():
    txt_path = r"C:\download.txt"

    try:
        url = read_download_link_from_file(txt_path)
        print(f"从 {txt_path} 读取到链接: {url}")
    except Exception as e:
        print(f"读取文件失败: {e}")
        return

    try:
        gid = add_uri_to_aria2(url)
        print(f"任务已推送到 aria2，GID: {gid}")
    except Exception as e:
        print(f"推送到 aria2 失败: {e}")


if __name__ == "__main__":
    main()
