"""One fresh interpreter per probe. Only the target call can count as failure."""

import importlib
import inspect
import json
import sys
from pathlib import Path


def supported(value):
    if type(value) is list:
        return all(map(supported, value))
    if type(value) is dict:
        return all(type(k) is str and supported(v) for k, v in value.items())
    return type(value) in (bool, int, float, str, type(None))


def main():
    path, name, value, capture = json.load(sys.stdin)
    root = Path.cwd()
    sys.path[:0] = [str(root), str(root / "src")]
    parts = Path(path).with_suffix("").parts
    if parts[0] == "src" and not (root / "src/__init__.py").exists():
        parts = parts[1:]
    module = importlib.import_module(".".join(parts))
    if Path(module.__file__).resolve() != root / path:
        return
    fn = vars(module)[name]
    if (
        not inspect.isfunction(fn)
        or fn.__module__ != module.__name__
        or fn.__code__.co_flags
        & (inspect.CO_GENERATOR | inspect.CO_COROUTINE | inspect.CO_ASYNC_GENERATOR)
    ):
        return
    inspect.signature(fn, follow_wrapped=False).bind(value)
    result = "ok"
    try:
        output = fn(value)
    except Exception as error:  # noqa: BLE001 - measuring arbitrary target exceptions
        frame = error.__traceback__
        site = None
        while frame:
            code = frame.tb_frame.f_code
            source = Path(code.co_filename)
            if source.is_absolute() and source.is_relative_to(root):
                site = f"{source.relative_to(root).as_posix()}:{frame.tb_lineno} {code.co_qualname}"
            frame = frame.tb_next
        if not site:
            return
        result = f"{type(error).__module__}.{type(error).__qualname__} @ {site}"
    if capture:
        if result != "ok" or not supported(output):
            return
        result = json.dumps(output, allow_nan=False, sort_keys=True)
    Path(sys.argv[1]).write_text(result, "utf8")


if __name__ == "__main__":
    main()
