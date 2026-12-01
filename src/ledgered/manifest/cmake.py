import re

# Comments (`#...`, `#[[ ... ]]`), quoted strings, parentheses, line breaks and unquoted words
CMAKE_TOKEN = re.compile(
    r"(?P<comment>#\[(?P<eq>=*)\[.*?\](?P=eq)\]|#[^\n]*)"
    r'|(?P<string>"(?:[^"\\]|\\.)*")'
    r'|(?P<other>[()]|\n|[^\s()"#]+)',
    re.DOTALL,
)


def cmake_tokens(content: str) -> list[tuple[str | None, str]]:
    return [(m.lastgroup, m.group()) for m in CMAKE_TOKEN.finditer(content) if m.lastgroup != "comment"]


def ledger_app_start(tokens: list[tuple[str | None, str]]) -> int | None:
    """Index of the first token following the `ledger_app(` call, if any"""
    for i, (kind, text) in enumerate(tokens[:-1]):
        if kind == "other" and text.lower() == "ledger_app" and tokens[i + 1] == ("other", "("):
            return i + 2
    return None


def is_ledger_app(content: str) -> bool:
    """Whether a CMakeLists.txt calls the SDK `ledger_app()`"""
    return ledger_app_start(cmake_tokens(content)) is not None
