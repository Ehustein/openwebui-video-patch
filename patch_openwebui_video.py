#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Open WebUI Video Patch
======================
让 Open WebUI 把视频附件 / video_url 内容以 base64 形式传给模型，
使 Basalt 等具备视频理解能力的模型可以直接"看视频"。

用法:
    python patch_openwebui_video.py status
    python patch_openwebui_video.py apply [--middleware PATH] [--max-video-mb N] [--dry-run]
    python patch_openwebui_video.py revert [--backup FILE]

打补丁前会自动备份原文件；补丁后语法检查失败会自动回滚。
"""

import argparse
import os
import py_compile
import re
import shutil
import sys
import tempfile
import textwrap
from datetime import datetime
from pathlib import Path

MARKER = "openwebui-video-patch"

# 匹配 convert_url_images_to_base64 函数体（到下一个顶层 def/class/装饰器/文件结尾为止）
FUNC_RE = re.compile(r"(?ms)^async def convert_url_images_to_base64\(.*?(?=^@|^async def |^def |^class |\Z)")

# 视频附件注入的插入锚点（按顺序尝试）
ANCHORS = ["await apply_message_user_access"]

DEFAULT_MAX_VIDEO_MB = 100


WRAPPER_TEMPLATE = '''
# >>> {marker} >>>
async def _ovp_fetch_base64(url, max_bytes=__MAX_BYTES__):
    import asyncio
    import base64
    import mimetypes
    import urllib.request

    def _read():
        req = urllib.request.Request(url, headers={{"User-Agent": "Mozilla/5.0"}})
        with urllib.request.urlopen(req, timeout=120) as resp:
            return resp.read()

    data = await asyncio.to_thread(_read)
    if max_bytes and len(data) > max_bytes:
        raise ValueError("video too large (%d bytes > %d)" % (len(data), max_bytes))
    ctype = mimetypes.guess_type(url.split("?")[0])[0] or "video/mp4"
    return "data:%s;base64,%s" % (ctype, base64.b64encode(data).decode("ascii"))


_orig_ovp_convert = convert_url_images_to_base64


async def convert_url_images_to_base64(form_data, user=None):
    """{marker}: images keep original logic; video_url parts are converted to base64."""
    form_data = await _orig_ovp_convert(form_data, user)
    logger = logging.getLogger(__name__)
    for message in form_data.get("messages", []):
        content = message.get("content")
        if not isinstance(content, list):
            continue
        new_content = []
        for item in content:
            if isinstance(item, dict) and item.get("type") in ("video_url", "input_video"):
                raw = item.get("video_url") if item.get("type") == "video_url" else item.get("input_video")
                url = (raw.get("url") if isinstance(raw, dict) else raw) or ""
                if isinstance(url, str) and url and not url.startswith("data:"):
                    try:
                        b64 = await _ovp_fetch_base64(url)
                        key = "input_video" if item.get("type") == "input_video" else "video_url"
                        new_content.append({{"type": item.get("type"), key: {{"url": b64}}}})
                        continue
                    except Exception as exc:
                        logger.warning("%s: failed to convert %s: %s", "{marker}", url, exc)
            new_content.append(item)
        message["content"] = new_content
    return form_data
# <<< {marker} <<<
'''.strip("\n")

INJECT_TEMPLATE = '''\
# >>> {marker}: video attachments >>>
for _ovp_msg in form_data["messages"]:
    if _ovp_msg.get("role") != "user":
        continue
    _ovp_videos = [
        f for f in _ovp_msg.get("files") or []
        if f.get("type") == "video"
        or (f.get("content_type") or "").startswith("video/")
    ]
    if not _ovp_videos:
        continue
    _ovp_content = _ovp_msg.get("content", "")
    if isinstance(_ovp_content, str):
        _ovp_content = [{{"type": "text", "text": _ovp_content}}] if _ovp_content else []
    elif not isinstance(_ovp_content, list):
        continue
    _ovp_content.extend(
        {{"type": "video_url", "video_url": {{"url": f["url"]}}}}
        for f in _ovp_videos if f.get("url")
    )
    _ovp_msg["content"] = _ovp_content
# <<< {marker}: video attachments <<<'''


def find_middleware(explicit=None):
    if explicit:
        p = Path(explicit).expanduser()
        if p.is_file():
            return p
        sys.exit("[!] 文件不存在: %s" % p)

    candidates = []
    appdata = os.environ.get("APPDATA")
    if appdata:  # Windows 独立安装包
        candidates.append(
            Path(appdata) / "open-webui" / "python" / "Lib" / "site-packages"
            / "open_webui" / "utils" / "middleware.py"
        )
    candidates.append(
        Path("/usr/local/lib/python3.11/site-packages/open_webui/utils/middleware.py")
    )
    try:  # 当前 Python 环境（pip install open-webui）
        import importlib.util
        spec = importlib.util.find_spec("open_webui")
        if spec and spec.submodule_search_locations:
            candidates.append(
                Path(list(spec.submodule_search_locations)[0]) / "utils" / "middleware.py"
            )
    except Exception:
        pass

    for c in candidates:
        if c.is_file():
            return c
    sys.exit("[!] 未能自动定位 middleware.py，请用 --middleware 指定路径")


def compile_ok(text, hint_path):
    fd, tmp = tempfile.mkstemp(suffix=".py")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        py_compile.compile(tmp, cfile=tmp + "c", doraise=True)
        return True
    except Exception as exc:
        print("[!] 语法检查失败: %s (%s)" % (hint_path, exc), file=sys.stderr)
        return False
    finally:
        for p in (tmp, tmp + "c"):
            try:
                os.unlink(p)
            except OSError:
                pass


def do_status(args):
    path = find_middleware(args.middleware)
    src = path.read_text(encoding="utf-8")
    backups = sorted(path.parent.glob(path.name + ".video-patch-*"))
    print("middleware.py :", path)
    print("补丁状态      :", "已打补丁 ✔" if MARKER in src else "未打补丁")
    print("可用备份      :", len(backups))
    for b in backups:
        print("  -", b.name)


def do_apply(args):
    path = find_middleware(args.middleware)
    src = path.read_text(encoding="utf-8")

    if MARKER in src:
        sys.exit("[!] 该文件已包含补丁标记。如需重新打补丁，请先执行 revert。")

    # --- 补丁 1：包装 convert_url_images_to_base64 ---
    m = FUNC_RE.search(src)
    if not m:
        sys.exit("[!] 未找到 convert_url_images_to_base64 函数，"
                 "当前 Open WebUI 版本可能不兼容，请提 issue 反馈版本号。")
    max_bytes = args.max_video_mb * 1024 * 1024 if args.max_video_mb > 0 else 0
    wrapper = (WRAPPER_TEMPLATE
               .replace("{marker}", MARKER)
               .replace("__MAX_BYTES__", str(max_bytes)))
    patched = src[:m.end()] + "\n\n" + wrapper + "\n" + src[m.end():]

    # --- 补丁 2：在锚点前注入视频附件处理 ---
    placed = False
    for anchor in ([args.anchor] if args.anchor else ANCHORS):
        idx = patched.find(anchor)
        if idx == -1:
            continue
        line_start = patched.rfind("\n", 0, idx) + 1
        indent = patched[line_start:idx]
        indent = indent if indent.strip() == "" and "\n" not in indent else ""
        block = textwrap.indent(INJECT_TEMPLATE.format(marker=MARKER), indent or "            ")
        patched = patched[:line_start] + block + "\n" + patched[line_start:]
        placed = True
        break
    if not placed:
        sys.exit("[!] 未找到注入锚点 (%s)，可用 --anchor 手动指定一行代码文本。"
                 % ", ".join(ANCHORS))

    if not compile_ok(patched, str(path)):
        sys.exit("[!] 补丁未通过语法检查，未写入任何文件。")

    if args.dry_run:
        print("[dry-run] 补丁可以成功应用，未写入文件。")
        return

    backup = path.with_name(path.name + ".video-patch-" + datetime.now().strftime("%Y%m%d%H%M%S"))
    shutil.copy2(path, backup)
    path.write_text(patched, encoding="utf-8")

    try:
        py_compile.compile(str(path), cfile=str(backup) + "c", doraise=True)
    except Exception:
        shutil.copy2(backup, path)
        sys.exit("[!] 写入后校验失败，已回滚到备份: %s" % backup)

    print("[✔] 视频补丁应用成功")
    print("    目标文件  :", path)
    print("    备份文件  :", backup)
    print("    请重启 Open WebUI 使补丁生效。")


def do_revert(args):
    path = find_middleware(args.middleware)
    if args.backup:
        backup = Path(args.backup).expanduser()
        if not backup.is_file():
            sys.exit("[!] 备份文件不存在: %s" % backup)
    else:
        backups = sorted(path.parent.glob(path.name + ".video-patch-*"))
        if not backups:
            sys.exit("[!] 未找到备份文件，无法自动还原。")
        backup = backups[-1]

    text = backup.read_text(encoding="utf-8")
    if not compile_ok(text, str(backup)):
        sys.exit("[!] 备份文件语法异常，未还原。")
    shutil.copy2(backup, path)
    print("[✔] 已从备份还原:", backup)
    print("    请重启 Open WebUI。")


def main():
    parser = argparse.ArgumentParser(description="Open WebUI 视频补丁工具")
    parser.add_argument("--middleware", help="middleware.py 的路径（默认自动检测）")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_status = sub.add_parser("status", help="查看补丁状态")
    p_status.set_defaults(func=do_status)

    p_apply = sub.add_parser("apply", help="应用补丁")
    p_apply.add_argument("--max-video-mb", type=int, default=DEFAULT_MAX_VIDEO_MB,
                         help="视频大小上限 MB，0 表示不限制（默认 %d）" % DEFAULT_MAX_VIDEO_MB)
    p_apply.add_argument("--dry-run", action="store_true", help="只测试，不写入文件")
    p_apply.add_argument("--anchor", help="自定义注入锚点（一行代码文本）")
    p_apply.set_defaults(func=do_apply)

    p_revert = sub.add_parser("revert", help="从备份还原")
    p_revert.add_argument("--backup", help="指定备份文件（默认取最新备份）")
    p_revert.set_defaults(func=do_revert)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
