"""Independent maintenance tasks. No upstream code or generated patches included."""

from .upstream_cases import Case

HUMANIZE = (
    ("4.16.0", "353eb2f34c09d098b2880eee8bef21832eae6d174f48c5762fff7e5fcb74d01d"),
    ("4.17.0", "02d0899527760efe18011944f882df4970943b4cdff7b5a0ba7fed43a576ef98"),
)
SEMVER = (
    ("3.0.1", "2a23844ba1647362c7490fe3995a86e097bb590d16f0f32dfc383008f19e4cdf"),
    ("3.0.2", "b1ea4686fe70b981f85359eda33199d60c53964284e0cfb4977d243e37cf4bf4"),
    ("3.0.4", "9c824d87ba7f7ab4a1890799cec8596f15c1241cb473404ea1cb0c55e4b04746"),
    ("3.1.0", "6e4998f8b4762acdfea85f9bfd5b4032e0bb50038dc04bf82011b42d5d1145c5"),
    ("3.1.1", "c00cf7dac88a352bc6a4a997d6ac0bf95ba835c589bc0c54f7b76f9e2a45123a"),
)

CASES = (
    Case(
        "fraction",
        "humanize",
        "humanize",
        HUMANIZE,
        "fractional should display an integer when a limited fraction rounds to a whole.",
        "from humanize import fractional\n",
        ("assert fractional(1.99999) == '2'", "assert fractional(1.5) == '1 1/2'"),
        (
            "assert fractional(0.00001) == '0'",
            "assert fractional(-1.99999) == '-2'",
            "assert fractional(2.00001) == '2'",
            "assert fractional(0.5) == '1/2'",
        ),
    ),
    Case(
        "metric",
        "humanize",
        "humanize",
        HUMANIZE,
        "metric must preserve requested significant digits after rounding carries.",
        "from humanize import metric\n",
        ("assert metric(9.999) == '10.0'", "assert metric(1.23) == '1.23'"),
        (
            "assert metric(99.99) == '100'",
            "assert metric(9999.9) == '10.0 k'",
            "assert metric(0.009999) == '10.0 m'",
            "assert metric(999.99) == '1.00 k'",
        ),
    ),
    Case(
        "intword",
        "humanize",
        "humanize",
        HUMANIZE,
        "intword should advance to the next named unit when a large value rounds up.",
        "from humanize import intword\n",
        ("assert intword(10**30-1) == '1.0 nonillion'", "assert intword(10**9) == '1.0 billion'"),
        (
            "assert intword(10**33-1) == '1.0 decillion'",
            "assert intword(10**36-1) == '1000.0 decillion'",
            "assert intword(999999999) == '1.0 billion'",
            "assert intword(42) == '42'",
        ),
    ),
    Case(
        "replace",
        "semver",
        "semver",
        SEMVER[:2],
        "Version.replace should preserve the concrete subclass of the receiver.",
        "from semver import Version\nclass Child(Version): pass\nclass Leaf(Child): pass\n",
        (
            "assert type(Child(1).replace(minor=2)) is Child",
            "assert str(Version(2).replace(patch=3)) == '2.0.3'",
        ),
        (
            "assert type(Leaf(2).replace(build='abc')) is Leaf",
            "assert type(Child(2).replace()) is Child",
            "assert str(Leaf(1,2,3).replace(major=4)) == '4.2.3'",
            "assert type(Version(1).replace()) is Version",
        ),
    ),
    Case(
        "build",
        "semver",
        "semver",
        SEMVER[2:4],
        "Version.bump_build should advance nonnumeric build labels without changing the release.",
        "from semver import Version\n",
        (
            "assert str(Version.parse('1.2.3+foo').bump_build()) == '1.2.3+foo.0'",
            "assert str(Version.parse('1.2.3+x.2').bump_build()) == '1.2.3+x.3'",
        ),
        (
            "assert str(Version.parse('2.0.0+bar.xyz').bump_build()) == '2.0.0+bar.xyz.0'",
            "assert str(Version.parse('2.0.1-rc.2+nightly').bump_build()) == '2.0.1-rc.2+nightly.0'",
            "assert str(Version.parse('3.1.0+9').bump_build()) == '3.1.0+10'",
            "assert str(Version(3).bump_build()) == '3.0.0+build.1'",
        ),
    ),
    Case(
        "legacy",
        "semver",
        "semver",
        SEMVER[3:],
        "Version.next_version should increment legacy rc counters when advancing prereleases.",
        "from semver import Version\ndef advance(s): return str(Version.parse(s).next_version('prerelease'))\n",
        (
            "assert advance('1.2.3-rc3') == '1.2.3-rc4'",
            "assert advance('1.2.3-rc.3') == '1.2.3-rc.4'",
        ),
        (
            "assert advance('2.0.1-rc19') == '2.0.1-rc20'",
            "assert advance('1.2.3-rc9+build.1') == '1.2.4-rc10'",
            "assert advance('2.0.1-rc.9') == '2.0.1-rc.10'",
            "assert advance('3.0.0') == '3.0.1-rc.1'",
        ),
    ),
)
