import logging
from dataclasses import dataclass
from pathlib import Path
from typing import IO

import tomli

from ledgered.serializers import Jsonable

from .app import AppConfig
from .cmake import is_ledger_app
from .constants import BUILD_SYSTEMS, MANIFEST_FILE_NAME
from .metadata import MetadataConfig
from .tests import PyTestsConfig, TestsConfig, UnitTestsConfig
from .use_cases import UseCasesConfig


@dataclass
class Manifest(Jsonable):
    app: AppConfig
    use_cases: UseCasesConfig | None
    unit_tests: UnitTestsConfig | None
    pytests: list[PyTestsConfig | TestsConfig]
    metadata: MetadataConfig | None

    def __init__(
        self,
        app: dict,
        tests: dict | None = None,  # keep the old tests name for backward compatibility
        pytest: dict | None = None,
        unit_tests: dict | None = None,
        use_cases: dict | None = None,
        metadata: dict | None = None,
    ) -> None:
        self.app = AppConfig(**app)
        self.use_cases = None if use_cases is None else UseCasesConfig(**use_cases)
        self.pytests = []

        if tests is not None:
            self.pytests.append(TestsConfig(**tests))

        if pytest is not None:
            for key in list(pytest):
                self.pytests.append(PyTestsConfig(key=key, **pytest[key]))

        if unit_tests is not None:
            self.unit_tests = UnitTestsConfig(**unit_tests)
        else:
            self.unit_tests = None

        self.metadata = None if metadata is None else MetadataConfig(**metadata)

    @classmethod
    def from_string(cls, content: str) -> "Manifest":
        return cls(**tomli.loads(content))

    @classmethod
    def from_io(cls, manifest_io: IO) -> "Manifest":
        return cls(**tomli.load(manifest_io))

    @classmethod
    def from_path(cls, path: Path) -> "Manifest":
        if path.is_dir():
            path = path / MANIFEST_FILE_NAME
        assert path.is_file(), f"'{path.resolve()}' is not a manifest file."
        return cls(**tomli.load(path.open("rb")))

    def build_file(self, base_directory: str | Path) -> Path:
        """App build file: `Cargo.toml` (Rust), `CMakeLists.txt` calling `ledger_app()` or `Makefile` (C)."""
        build_directory = Path(base_directory) / self.app.build_directory
        if self.app.is_rust:
            return build_directory / "Cargo.toml"
        build_file = build_directory / "CMakeLists.txt"
        if build_file.is_file() and is_ledger_app(build_file.read_text()):
            return build_file
        return build_directory / "Makefile"

    def build_system(self, base_directory: str | Path) -> str:
        """`cargo`, `cmake` or `Makefile`."""
        return BUILD_SYSTEMS[self.build_file(base_directory).name]

    def check(self, base_directory: str | Path) -> None:
        base_directory = Path(base_directory)
        assert base_directory.is_dir(), f"Given '{base_directory}' must be a directory"
        build_file = self.build_file(base_directory)
        logging.info("Checking existence of file %s", build_file)
        assert build_file.is_file(), (
            f"No file '{build_file}' (from the given base directory "
            f"'{base_directory}' + the manifest path '{self.app.build_directory}') was found"
        )
