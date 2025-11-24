import os
import time
from avoid_bot_detectionV1 import crawl_single

def extract_failed_post_ids(logs):
    """从日志中提取失败的 post_id"""
    failed_ids = set()
    for log in logs:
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
    file_path = os.path.join(os.getcwd(), filename)
    with open(file_path, "w", encoding="utf-8") as file:
        for log in logs:
            file.write(log + "\n")
    return file_path

def read_log_file(log_path):
    with open(log_path, "r", encoding="utf-8") as f:
        return [line.strip() for line in f if line.strip()]

def retry_failed_posts(log_path, max_retries=5, delay=2):
    all_logs = read_log_file(log_path)
    retry_count = 0
    while retry_count < max_retries:
        failed_ids = extract_failed_post_ids(all_logs)
        if not failed_ids:
            print("[✓] 没有失败的 post_id，重试完成！")
            break
        retry_count += 1
        print(f"\n========== 重试第 {retry_count} 轮 ==========")
        print(f"[*] 发现 {len(failed_ids)} 个失败的 post_id: {failed_ids}")
        retry_logs = []
        for post_id in failed_ids:
            print(f"[*] 重新爬取 post_id: {post_id}")
            res = crawl_single(post_id)
            if res:
                retry_logs.append(res['msg'])
                all_logs.append(res['msg'])
            else:
                retry_logs.append(f"/{post_id} 未知错误")
                all_logs.append(f"/{post_id} 未知错误")
            time.sleep(delay)
        print(f"========== 重试第 {retry_count} 轮结果 ==========")
        for log in retry_logs:
            print(log)
        new_failed_ids = extract_failed_post_ids(retry_logs)
        if not new_failed_ids:
            print(f"[✓] 重试第 {retry_count} 轮成功，所有 post_id 已修复！")
            break
    if retry_count >= max_retries:
        print(f"[!] 达到最大重试次数 ({max_retries})，停止重试")
        final_failed = extract_failed_post_ids(all_logs)
        if final_failed:
            print(f"[!] 仍有 {len(final_failed)} 个失败的 post_id: {final_failed}")
    log_filename = "log_reduction.txt"
    log_path = save_logs(all_logs, log_filename)
    print(f"[✓] 所有日志已保存到: {log_path}")

if __name__ == "__main__":
    log_path = r"C:\git\downloader\log.txt"
    if not os.path.isfile(log_path):
        print(f"[!] 文件不存在: {log_path}")
    else:
        retry_failed_posts(log_path)
