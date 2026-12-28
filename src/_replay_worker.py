"""Run as python -c in the temporary repo. Export failure kinds, never exception text."""

import inspect
import json
import sys
import unittest.case
from pathlib import Path

import pytest


class Evidence:
    def pytest_collection_modifyitems(self, items):
        root = Path.cwd()
        for item in items:
            if not isinstance(item, pytest.Function):
                continue
            try:
                code = inspect.unwrap(item.obj).__code__
                path = Path(code.co_filename).resolve()
                if path != item.path.resolve() or not path.is_relative_to(root):
                    continue
                origin = {
                    "name": code.co_qualname,
                    "path": path.relative_to(root).as_posix(),
                    "line": code.co_firstlineno,
                }
                item.user_properties.append(("medic.origin", json.dumps(origin)))
            except (ValueError, TypeError, OSError, AttributeError, RuntimeError):
                continue

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        # pytest's unittest adapter populates call.excinfo during the hook.
        yield
        if call.when != "call" or call.excinfo is None:
            return
        exc = call.excinfo
        # unittest assertions raise inside the standard library. Attribute
        # those only to the direct caller outside unittest.case.
        frames = exc.traceback
        index = len(frames) - 1
        if issubclass(exc.type, AssertionError):
            library = Path(unittest.case.__file__).resolve()
            while index > 0 and Path(str(frames[index].path)).resolve() == library:
                index -= 1
        frame = frames[index]
        path = Path(str(frame.path)).resolve()
        kind = "exception"
        if issubclass(exc.type, AssertionError) and path == item.path.resolve():
            kind = "assertion"
        elif issubclass(exc.type, (ImportError, AttributeError, TypeError)):
            kind = "interface"
        elif issubclass(exc.type, OSError):
            kind = "environment"
        site = (
            path.relative_to(Path.cwd()).as_posix()
            if path.is_relative_to(Path.cwd())
            else "<external>"
        )
        item.user_properties.extend(
            [
                ("medic.kind", kind),
                ("medic.class", exc.type.__name__),
                ("medic.site", f"{site}:{frame.lineno + 1}"),
            ]
        )


if __name__ == "__main__":
    sys.exit(pytest.main(sys.argv[1:], plugins=[Evidence()]))
