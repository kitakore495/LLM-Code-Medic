"""Historical releases, independent test inputs and public task descriptions."""

from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile

from src.verify import run_tests


@dataclass(frozen=True)
class Case:
    name: str
    package: str
    module: str
    releases: tuple[tuple[str, str], ...]
    query: str
    setup: str
    visible: tuple[str, ...]
    hidden: tuple[str, ...]

    def files(self, directory, index=0):
        version, checksum = self.releases[index]
        wheel = Path(directory) / f"{self.package}-{version}-py3-none-any.whl"
        if sha256(wheel.read_bytes()).hexdigest() != checksum:
            raise ValueError(f"Wrong wheel digest: {wheel.name}")
        with ZipFile(wheel) as archive:
            files = {
                name: archive.read(name).decode("utf8")
                for name in archive.namelist()
                if name.startswith(self.module + "/") and name.endswith(".py")
            }
        files["test_public.py"] = self.tests(self.visible)
        return files

    def tests(self, checks):
        # Ensure pytest imported the staged distribution, not a globally installed copy.
        return (
            f"from pathlib import Path\nimport {self.module}\n"
            f"assert Path({self.module}.__file__).resolve().parent == Path(__file__).resolve().parent / '{self.module}'\n"
            + self.setup
            + "".join(f"\ndef test_{i}():\n    {expr}\n" for i, expr in enumerate(checks))
        )

    def accept(self, files):
        return run_tests({**files, "test_unseen.py": self.tests(self.hidden)})


CASES = (
    Case(
        "counts",
        "more_itertools",
        "more_itertools",
        (
            ("10.5.0", "037b0d3203ce90cca8ab1defbbdac29d5f993fc20131f3664dc8d6acfa872aef"),
            ("10.6.0", "6eb054cb4b6db1473f6e15fcc676a08e4732548acd47c708f0e179c2c7c01e89"),
        ),
        "sample should reject undersized counted populations in strict mode.",
        """import pytest
from more_itertools import sample
""",
        (
            "with pytest.raises(ValueError): sample(['a'], 3, counts=[2], strict=True)",
            "assert sorted(sample('ab', 2, counts=[1,1], strict=True)) == ['a','b']",
        ),
        (
            "with pytest.raises(ValueError): sample(iter('ab'), 4, counts=iter([1,2]), strict=True)",
            "assert sorted(sample('ab', 5, counts=[0,2])) == ['b','b']",
            "assert sample('a', 2, counts=[4], strict=True) == ['a','a']",
            "with pytest.raises(ValueError): sample('a', 2, strict=True)",
        ),
    ),
    Case(
        "bounds",
        "packaging",
        "packaging",
        (
            ("24.1", "5b8f2217dbdbd2f7f384c41c628544e6d52f2d0f53c6d0c3ea61aa5d1d7ff124"),
            ("24.2", "09abb1bccd265c01f4a3aa3f7a7db064b36514d2cba19a2f694fe6150451a759"),
        ),
        "Specifier should infer prerelease support for strict inequalities with prerelease bounds.",
        "from packaging.specifiers import Specifier\n",
        (
            "assert Specifier('>1.0a1').contains('1.0a2')",
            "assert not Specifier('>1.0').contains('1.1a1')",
        ),
        (
            "assert Specifier('<2.0rc2').contains('2.0rc1')",
            "assert Specifier('>2.dev1').contains('2.dev2')",
            "assert not Specifier('>1a1', prereleases=False).contains('1a2')",
            "assert not Specifier('!=1.0a1').prereleases",
        ),
    ),
    Case(
        "crlf",
        "python_dotenv",
        "dotenv",
        (
            ("1.2.4", "42269a8a5b3fd54ffa6f3d84b18abed50064717576b4ecf03dc4a55d8aa04fdc"),
            ("1.2.5", "073c49d7fb901a4825ab4a42bb8c4b18e1a13b7b920344888a6f40dc1f9ae300"),
        ),
        "parse_stream must consume a whole CRLF after an invalid line and preserve source boundaries.",
        """from io import StringIO
from dotenv.parser import parse_stream

def read(text):
    return list(parse_stream(StringIO(text)))
""",
        (
            r"assert read('bad row\r\nA=1\r\n')[0].original.string == 'bad row\r\n'",
            r"assert read('A=1\n')[0].value == '1'",
        ),
        (
            r"assert len(read('bad row\r\n')) == 1",
            r"assert read('bad row\r\nbad row\r\nA=z')[2].original.line == 3",
            r"assert read('bad row\rA=2')[1].original.line == 2",
            r"assert read('bad row\nA=3')[1].original.string == 'A=3'",
        ),
    ),
)


def expected(case):
    return {
        f"{module}::test_{i}"
        for module, checks in (("test_public", case.visible), ("test_unseen", case.hidden))
        for i in range(len(checks))
    }


def passed(check, case):
    return (
        not check.get("error")
        and check["exit"] == 0
        and set(check["cases"]) == expected(case)
        and set(check["cases"].values()) == {"passed"}
    )


def qualify(case, directory):
    old, new = (case.files(directory, i) for i in (0, 1))
    for name, checks in (("test_public.py", case.visible), ("test_unseen.py", case.hidden)):
        run = run_tests(
            {**{k: v for k, v in old.items() if k != "test_public.py"}, name: case.tests(checks)}
        )
        if (
            run.get("error")
            or run["exit"] != 1
            or len(run["cases"]) != len(checks)
            or "failure" not in run["cases"].values()
        ):
            raise ValueError(f"{case.name} cannot reproduce {name}")
    reference = case.accept(new)
    if not passed(reference, case):
        raise ValueError(
            f"{case.name} reference failed: {reference.get('error', reference['cases'])}"
        )
    return old
