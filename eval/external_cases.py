"""Manually chosen cross-module questions. The first label supplies the optional hint."""

BUDGETS = (1500, 3000, 6000)
# module directory -> distribution name, version, unrelated symbol
PACKAGES = {
    "click": ("click", "8.5.1", "join_options"),
    "packaging": ("packaging", "26.4", "parse_sdist_filename"),
    "httpx": ("httpx", "0.29.0", "get_environment_proxies"),
    "dotenv": ("python-dotenv", "1.2.4", "find_dotenv"),
}
# Expected positions point at actual implementations, excluding overload stubs.
QUESTIONS = {
    "click": [
        (
            "How are ANSI escape sequences removed from styled terminal output?",
            "termui.unstyle _compat.strip_ansi",
        ),
        (
            "How do table column widths ignore terminal color codes?",
            "formatting.measure_table _compat.term_len _compat.strip_ansi",
        ),
        (
            "How does clearing the screen check whether output is a terminal?",
            "termui.clear _compat.isatty",
        ),
        (
            "How does a decorator inject the current thread context into a callback?",
            "decorators.pass_context globals.get_current_context",
        ),
    ],
    "packaging": [
        (
            "How are compatibility tags read from a wheel archive name?",
            "utils.parse_wheel_filename tags.parse_tag",
        ),
        (
            "How is an optional dependency name made canonical before marker evaluation?",
            "markers._prepare_extra utils.canonicalize_name",
        ),
        (
            "How does the lock parser reject a distribution name that is not normalized?",
            "pylock._validate_normalized_name utils.is_normalized_name",
        ),
        (
            "How does the union of version intervals detect an empty range?",
            "ranges._union_ranges _ranges.range_is_empty",
        ),
    ],
    "httpx": [
        (
            "How does an iterable upload determine its length without consuming the stream?",
            "_content.encode_content _utils.peek_filelike_length",
        ),
        (
            "How are boolean fields converted to strings in form submissions?",
            "_content.encode_urlencoded_data _utils.primitive_value_to_str",
        ),
        (
            "How does request body encoding decide the size of a supplied file?",
            "_content.encode_request _content.encode_content _utils.peek_filelike_length",
        ),
        (
            "How is the type of a header value preserved when masking credentials?",
            "_models._obfuscate_sensitive_headers _utils.to_bytes_or_str",
        ),
    ],
    "dotenv": [
        (
            "How does changing a key preserve lines while parsing a configuration file?",
            "main.set_key parser.parse_stream",
        ),
        (
            "How does deleting a variable read individual bindings?",
            "main.unset_key parser.parse_stream parser.parse_binding",
        ),
        (
            "How are placeholders tokenized when interpolating environment values?",
            "main.resolve_variables variables.parse_variables",
        ),
        (
            "How does the command that lists variables read values from a file?",
            "cli.list_values main.dotenv_values",
        ),
    ],
}
