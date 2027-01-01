"""Preservation checks for the visible passes only. Require both releases to pass."""

PROBES = {
    "url": """assert 'href="/search?q=tea&amp;page=4"' in mistune.html('[tea](/search?q=tea&page=4)')""",
    "toc": """assert '#intro' in render((2, s, s) for s in ('intro', 'end'))""",
    "stream": """assert load(io.BytesIO(b'[app]\\non=true')) == {'app': {'on': True}}""",
    "types": """assert loads('ports=[80,443]') == {'ports': [80,443]}""",
}
TIMEOUT = 10
