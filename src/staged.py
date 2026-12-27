"""Read a Git index without checking out files or updating the working tree."""

import os
import re
import subprocess
from pathlib import PurePosixPath, PureWindowsPath

from .verify import snapshot_id
from .workspace import IGNORED, editable


class StageError(ValueError):
    pass


def git(root, *args, data=None):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(
        GIT_OPTIONAL_LOCKS="0",
        GIT_NO_LAZY_FETCH="1",
        GIT_NO_REPLACE_OBJECTS="1",
        GIT_TERMINAL_PROMPT="0",
    )
    try:
        return subprocess.run(
            ["git", "--literal-pathspecs", "-C", str(root), *args],
            env=env,
            input=data,
            capture_output=True,
            check=True,
            timeout=10,
        ).stdout
    except (OSError, subprocess.SubprocessError) as exc:
        raise StageError("无法读取 Git 暂存区，请检查 Git、仓库根目录和本地对象") from exc


def identity(root):
    if git(root, "rev-parse", "--show-prefix").strip():
        raise StageError("请打开 Git 仓库根目录")
    head = git(root, "rev-parse", "--revs-only", "HEAD")
    index = git(root, "ls-files", "--stage", "-z")
    # An intent-to-add entry looks like an empty blob in ls-files, yet will
    # not be committed. Keep genuine empty files, including package markers.
    flags = [
        "diff",
        "--cached",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--name-only",
        "-z",
    ]
    visible = set(git(root, *flags, "--ita-visible-in-index", "--").split(b"\0"))
    pending = visible - set(git(root, *flags, "--ita-invisible-in-index", "--").split(b"\0"))
    if pending:
        index = b"\0".join(e for e in index.split(b"\0") if e.partition(b"\t")[2] not in pending)
    return head, index


def supported(p):
    path = PurePosixPath(p)
    return (
        path.suffix == ".py"
        or path.name in {"pyproject.toml", "pytest.ini", "setup.cfg", "tox.ini"}
    ) and not any(x.startswith(".") or x.lower() in IGNORED for x in path.parts)


def read_files(root, index):
    ids = {}
    seen = set()
    for entry in index.split(b"\0")[:-1]:
        meta, raw = entry.split(b"\t", 1)
        mode, oid, stage = meta.split()
        if stage != b"0":
            raise StageError("存在未解决的合并冲突，请先解决")
        p = raw.decode("utf8")
        if mode not in {b"100644", b"100755"} or not supported(p):
            continue
        if (
            p.casefold() in seen
            or PureWindowsPath(p).drive
            or p.startswith("/")
            or "\\" in p
            or ":" in p
            or any(ord(x) < 32 for x in p)
            or any(
                x.endswith((" ", "."))
                or getattr(os.path, "isreserved", lambda name: PureWindowsPath(name).is_reserved())(
                    x
                )
                for x in p.split("/")
            )
        ):
            raise StageError("暂存路径不适用于本机或存在大小写冲突")
        seen.add(p.casefold())
        ids[p] = oid
    if not ids:
        return {}
    if len(ids) > 2000:
        raise StageError("暂存快照超过 2000 个文件")
    data = b"".join(oid + b"\n" for oid in ids.values())
    sizes = git(root, "cat-file", "--batch-check=%(objectsize)", data=data).splitlines()
    if len(sizes) != len(ids) or not all(x.isdigit() for x in sizes):
        raise StageError("暂存对象不可读")
    if max(map(int, sizes)) > 512000 or sum(map(int, sizes)) > 12_000_000:
        raise StageError("暂存快照超过单文件或总大小限制")
    blobs = git(root, "cat-file", "--batch", data=data)
    files = {}
    offset = 0
    for (path, oid), size in zip(ids.items(), sizes, strict=True):
        header = oid + b" blob " + size + b"\n"
        if not blobs.startswith(header, offset):
            raise StageError("暂存文件读取不完整")
        offset += len(header)
        files[path] = blobs[offset : offset + int(size)].decode("utf8")
        offset += int(size) + 1
    return files


def stamp(state):
    head, index = state
    return snapshot_id({"HEAD": head.hex(), "index": index.hex()})


def added_lines(patch):
    lines = set()
    for m in re.finditer(rb"^@@ -[0-9,]+ \+(\d+)(?:,(\d+))? @@", patch, re.MULTILINE):
        start = int(m[1])
        lines.update(range(start, start + int(m[2] or b"1")))
    return lines


def staged(root):
    before = identity(root)
    head, index = before
    files = read_files(root, index)
    diff = [
        "diff",
        "--cached",
        "--no-ext-diff",
        "--no-textconv",
        "--no-renames",
        "--no-color",
        "--no-relative",
        "--ita-invisible-in-index",
        "--ignore-submodules=none",
    ]
    status = git(root, *diff, "--name-status", "-z", "--").split(b"\0")[:-1]
    targets = {}
    notes = []
    count = 0
    for kind, raw in zip(status[::2], status[1::2], strict=True):
        p = raw.decode("utf8")
        if kind == b"D":
            notes.append(f"{p} · 删除，无新行")
        elif p not in files:
            notes.append(f"{p} · 未纳入 Python 快照")
        elif not editable(p):
            notes.append(f"{p} · 测试或配置已变更，按暂存版本运行，不做变异")
        else:
            count += 1
            if count > 32:
                raise StageError("暂存源码超过 32 个文件，请分批检查")
            patch = git(root, *diff, "--unified=0", "--inter-hunk-context=0", "--", p)
            lines = added_lines(patch)
            if lines:
                targets[p] = lines
            else:
                notes.append(f"{p} · 无可读新增行或修改行")
    if before != identity(root):
        raise StageError("读取时暂存区或 HEAD 改变，请重新检查")
    token = stamp(before)
    return (
        files,
        targets,
        {
            "base": head.decode().strip()[:10] or "首次提交",
            "notes": notes,
            "changed": len(status) // 2,
            "token": token,
        },
    )
