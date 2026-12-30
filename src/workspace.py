"""One snapshot for retrieval, editing and both test runs."""

import os
import re
from hashlib import sha256
from pathlib import Path

IGNORED = {
    "venv",
    "env",
    "node_modules",
    "__pycache__",
    "dist",
    "build",
    "output",
    "site-packages",
    "demo",
    "runs",
}
SECRET = re.compile(
    r"(?i)(?:api[_-]?key|password|secret|access_token)\s*[:=]\s*['\"]\S+|sk-[a-zA-Z0-9_-]{12,}|AIza[\w-]{30,}|BEGIN .*PRIVATE KEY"
)


def snapshot(root: Path) -> dict[str, str]:
    if not root.is_dir():
        raise ValueError("请选择项目目录，文件路径只能作为焦点")
    files = {}
    size = 0

    def fail(exc):
        raise exc

    for folder, dirs, names in os.walk(root, onerror=fail):
        base = Path(folder)
        dirs[:] = sorted(
            d
            for d in dirs
            if d.lower() not in IGNORED
            and not d.startswith(".")
            and not (base / d).is_symlink()
            and not (base / d).is_junction()
            and not (base / d / "pyvenv.cfg").exists()
        )
        for name in sorted(names):
            p = base / name
            if name.startswith(".") or p.is_symlink() or not p.is_file():
                continue
            if p.suffix != ".py" and name not in {
                "pyproject.toml",
                "pytest.ini",
                "setup.cfg",
                "tox.ini",
            }:
                continue
            if p.stat().st_size > 512000:
                raise ValueError("文件超过 500 KiB，请缩小项目范围")
            data = p.read_bytes()
            size += len(data)
            if len(files) >= 2000 or size > 12_000_000:
                raise ValueError("快照超限，请选择较小项目")
            files[p.relative_to(root).as_posix()] = data.decode("utf-8")
    if not any(f.endswith(".py") for f in files):
        raise ValueError("没有可读取的 Python 文件")
    return files


def digest(text):
    return sha256(text.encode()).hexdigest()


def editable(path):
    p = Path(path)
    return (
        p.suffix == ".py"
        and not {"tests", "test"}.intersection(x.lower() for x in p.parts)
        and not p.name.lower().startswith(("test_", "conftest", "setup.", "settings.", "config."))
        and not p.name.lower().endswith("_test.py")
        and "config" not in (part.lower() for part in p.parts)
    )


class EditError(ValueError):
    """Stable validation code for clients and offline failure analysis."""

    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def apply_edits(files, allowed, edits):
    if not isinstance(edits, list) or not 1 <= len(edits) <= 12:
        raise EditError("protocol", "需要 1–12 个编辑块")
    changes = {}
    for edit in edits:
        if (
            not isinstance(edit, dict)
            or set(edit) != {"path", "old", "new"}
            or not all(isinstance(v, str) for v in edit.values())
        ):
            raise EditError("protocol", "编辑协议无效")
        p = edit["path"]
        if p not in allowed or p not in files or not editable(p):
            raise EditError("file_scope", "超出本次可编辑范围")
        source = files[p]
        eol = "\r\n" if "\r\n" in source else "\n"
        old, new = (edit[k].replace("\r\n", "\n").replace("\n", eol) for k in ("old", "new"))
        if not old.strip():
            raise EditError("blank", "旧文本不能为空")
        if old == new:
            raise EditError("unchanged", "新旧文本相同，没有产生修改")
        matches = source.count(old)
        if matches == 0:
            raise EditError("absent", "原始文件中找不到指定旧文本")
        if matches > 1:
            raise EditError("ambiguous", "旧文本在原始文件中出现多次，需要更长的定位片段")
        start = source.index(old)
        changes.setdefault(p, []).append((start, start + len(old), new))
    if len(changes) > 3:
        raise EditError("limit", "超过 3 个文件")
    result = files.copy()
    for p, spans in changes.items():
        limit = len(files[p])
        for a, b, text in sorted(spans, reverse=True):
            if b > limit:
                raise EditError("overlap", "编辑区间重叠")
            result[p] = result[p][:a] + text + result[p][b:]
            limit = a
        if not result[p].strip() or result[p] == files[p]:
            raise EditError("invalid", "空文件或无效修改")
        try:
            compile(result[p].encode(), p, "exec")
        except (SyntaxError, ValueError) as exc:
            raise EditError("compile", "候选无法编译") from exc
    return result
