import re

MAKE_FILE_NAME = "Makefile"
CMAKE_FILE_NAME = "CMakeLists.txt"
CARGO_FILE_NAME = "Cargo.toml"

_LEDGER_APP_CALL = re.compile(r"^\s*ledger_app\s*\(", re.MULTILINE)


def cmake_app_arguments(cmake_lists: str) -> str | None:
    """Text following the SDK `ledger_app(` call, None if there is none"""
    match = _LEDGER_APP_CALL.search(cmake_lists)
    return None if match is None else cmake_lists[match.end() :]


def is_cmake_app(cmake_lists: str) -> bool:
    return cmake_app_arguments(cmake_lists) is not None
