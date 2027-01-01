"""Validate complete browser canvas batches before publishing any file."""
import base64
import re
from pathlib import Path
from uuid import uuid4

from core.config import config


def images_root(category):
    return Path(config.get("export.images", "导出图片")).resolve() / category


def safe_part(value, fallback="未命名"):
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '_', str(value or '')).strip(' ._')[:60].rstrip(' .')
    if re.fullmatch(r'(?:CON|PRN|AUX|NUL|COM\d|LPT\d)(?:\..*)?', name, re.I):
        name = 'report_' + name[:53]
    return name or fallback


def write_images(category, folder, files, clean=True):
    root = images_root(category)
    name = safe_part(folder, 'report')
    prepared = {}
    for index, item in enumerate(files, 1):
        if not isinstance(item, dict):
            raise ValueError("图片条目格式不正确")
        raw = str(item.get("data") or "")
        blob = base64.b64decode(raw.split(",", 1)[-1] if raw.startswith("data:") else raw, validate=True)
        if blob.startswith(b'\xff\xd8\xff') and blob.endswith(b'\xff\xd9'):
            ext = '.jpg'
        elif blob.startswith(b'\x89PNG\r\n\x1a\n') and blob.endswith(b'IEND\xaeB\x60\x82'):
            ext = '.png'
        else:
            raise ValueError(f"第 {index} 张图片不是完整的 JPEG 或 PNG")
        stem = re.sub(r'\.(jpe?g|png)$', '', str(item.get("filename") or ''), flags=re.I)
        filename = safe_part(stem, f'{index:02d}') + ext
        if filename.casefold() in prepared:
            raise ValueError("本批图片存在重名文件")
        prepared[filename.casefold()] = (filename, blob)

    if clean:
        # Each export owns a folder. A failed retry cannot erase earlier work.
        name = name[:47].rstrip(' ._') + '_' + uuid4().hex[:12]
    target = root / name
    if target.resolve().parent != root.resolve() or target.is_symlink():
        raise ValueError("导出目录不正确")
    if clean:
        target.mkdir(parents=True, exist_ok=False)
    elif not target.is_dir():
        raise ValueError("续写目录不存在，请重新导出")
    saved = []
    try:
        for filename, blob in prepared.values():
            path = target / filename
            with path.open('xb') as stream:
                saved.append(path)
                stream.write(blob)
    except Exception:
        for path in saved:
            path.unlink(missing_ok=True)
        raise
    return target, list(map(str, saved))
