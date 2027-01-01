"""New upstream maintenance tasks, fixed before model collection."""

from .upstream_cases import Case

M = (
    ("3.0.2", "71481854c30fdbc938963d3605b72501f5c10a9320ecd412c121c163a1c7d205"),
    ("3.1.0", "b05198cf6d671b3deba6c87ec6cf0d4eb7b72c524636eddb6dbf13823b52cee1"),
    ("3.1.1", "02106ac2aa4f66e769debbfa028509a275069dcffce0dfa578edd7b991ee700a"),
)
T = (
    ("2.0.0", "b5bde28da1fed24b9bd1d4d2b8cba62300bfb4ec9a6187a957e8ddb9434c5224"),
    ("2.0.1", "939de3e7a6161af0c887ef91b7d41a53e7c5a1ca976325f429cb46ea9bc30ecc"),
    ("2.0.2", "2ebe24485c53d303f690b0ec092806a085f07af5a5aa1464f3931eec36caaa38"),
)
TOML = "import io, pytest\nfrom tomli import load, loads\n"
CASES = (
    Case(
        "quote",
        "mistune",
        "mistune",
        M[:2],
        "Rendering Markdown drops the quote marker on blank lines between quoted paragraphs.",
        "from mistune.renderers.markdown import MarkdownRenderer\nrender=mistune.create_markdown(renderer=MarkdownRenderer())\n",
        (r"assert render('> a\n>\n> b') == '> a\n> \n> b\n'", r"assert render('> x') == '> x\n'"),
        (
            r"assert render('> one\n> \n> two\n>\n> three') == '> one\n> \n> two\n> \n> three\n'",
            r"assert render('> x\n> y') == '> x\n> y\n'",
            r"assert render('plain') == 'plain\n'",
            r"assert render('> 猫\n>\n> 狗') == '> 猫\n> \n> 狗\n'",
        ),
    ),
    Case(
        "url",
        "mistune",
        "mistune",
        M[:2],
        "Query string separators are HTML escaped in parsed link destinations even when no HTML is requested.",
        "parse=mistune.create_markdown(renderer='ast')\ndef url(s): return parse(s)[0]['children'][0]['attrs']['url']\n",
        ("assert url('[x](/p?a=2&b=3)') == '/p?a=2&b=3'", "assert url('[x](/p)') == '/p'"),
        (
            "assert url('[z](https://a/?a&b&c)') == 'https://a/?a&b&c'",
            "assert url('![x](/img?w=3&h=4)') == '/img?w=3&h=4'",
            """assert 'href="/p?a=2&amp;b=3"' in mistune.html('[x](/p?a=2&b=3)')""",
            "assert url('[x](#local)') == '#local'",
        ),
    ),
    Case(
        "toc",
        "mistune",
        "mistune",
        M[1:],
        "Rendering an empty table of contents iterator emits dangling list markup. Preserve nonempty generators.",
        "from mistune.toc import render_toc_ul as render\n",
        ("assert render(iter([])) == ''", "assert render([]) == ''"),
        (
            "assert render(x for x in ()) == ''",
            "assert render(iter(())) == ''",
            """assert render(iter([(1,'x','A')])) == render([(1,'x','A')]) != ''""",
            """assert '#abc' in render((1,x,x) for x in ['a','abc'])""",
        ),
    ),
    Case(
        "stream",
        "tomli",
        "tomli",
        T[:2],
        "Reading a text stream should raise a type error explaining that binary mode is required.",
        TOML,
        (
            "with pytest.raises(TypeError,match='binary'): load(io.StringIO('x=1'))",
            "assert load(io.BytesIO(b'x=2')) == {'x':2}",
        ),
        (
            "with pytest.raises(TypeError,match='binary'): load(io.StringIO(''))",
            "with pytest.raises(TypeError): load(io.StringIO('bad data'))",
            "assert load(io.BytesIO(b'')) == {}",
            "assert load(io.BytesIO(b'x=2.5'),parse_float=str)['x']=='2.5'",
        ),
    ),
    Case(
        "float",
        "tomli",
        "tomli",
        T[:2],
        "Reject list and dictionary results of the custom floating point converter immediately with ValueError. Allow other result types.",
        TOML,
        (
            "with pytest.raises(ValueError): loads('x=1.2',parse_float=lambda s: [])",
            "assert loads('x=1.2',parse_float=str)['x']=='1.2'",
        ),
        (
            "with pytest.raises(ValueError): loads('y=2.5',parse_float=lambda s: {})",
            "with pytest.raises(ValueError): loads('v=[1.5]',parse_float=lambda s: [s])",
            "assert loads('x=3.5',parse_float=lambda s:(s,))['x']==('3.5',)",
            "assert loads('x=1.25')['x']==1.25",
        ),
    ),
    Case(
        "types",
        "tomli",
        "tomli",
        T[1:],
        "The string parser leaks attribute errors for non-text inputs. Report TypeError instead.",
        TOML,
        ("with pytest.raises(TypeError): loads(None)", "assert loads('x=1')=={'x':1}"),
        (
            "with pytest.raises(TypeError): loads(123)",
            "with pytest.raises(TypeError): loads([])",
            "with pytest.raises(TypeError): loads(b'x=1')",
            "assert loads('')=={}",
        ),
    ),
)
