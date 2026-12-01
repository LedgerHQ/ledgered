import re
import warnings
from enum import IntEnum, StrEnum, auto
from pathlib import Path
from typing import cast
from unittest.mock import patch

import tomli
from github import ContentFile as PyContentFile
from github import Github as PyGithub
from github import Repository as PyRepository
from github.GithubException import GithubException

from ledgered.manifest import MANIFEST_FILE_NAME, Manifest

LEDGER_ORG_NAME = "ledgerhq"
APP_PLUGIN_PREFIX = "app-plugin-"

# Rust applications declare their variants as Cargo features. Only two kinds of
# features are considered app variants: the `default` one (the standard build)
# and every feature whose name is prefixed with `variant_`. All other features
# are regular Cargo features and are not app variants. The feature name is what
# `cargo build --features <name>` expects, so it is kept as-is as the variant
# value. There is no `PARAM=value` notion as for C apps (`make COIN=...`);
# variants are selected through Cargo's `--features` flag.
RUST_VARIANT_PARAM = "--features"
RUST_VARIANT_DEFAULT = "default"
RUST_VARIANT_PREFIX = "variant_"

# C applications are built either with a `Makefile` or with a `CMakeLists.txt`
# (checked in that order).
C_BUILD_FILES = ("Makefile", "CMakeLists.txt")
CMAKE_BUILD_FILE = "CMakeLists.txt"
# CMake tokens: comments (`#...`, `#[[ ... ]]`, `#[=[ ... ]=]`), quoted strings, and
# parentheses, line breaks and unquoted words
CMAKE_TOKEN = re.compile(
    r"(?P<comment>#\[(?P<eq>=*)\[.*?\](?P=eq)\]|#[^\n]*)"
    r'|(?P<string>"(?:[^"\\]|\\.)*")'
    r'|(?P<other>[()]|\n|[^\s()"#]+)',
    re.DOTALL,
)


class Condition(IntEnum):
    WITH = auto()
    WITHOUT = auto()
    ONLY = auto()


class Visibility(StrEnum):
    """GitHub repository visibilities, as returned by `Repository.visibility`."""

    PUBLIC = "public"
    PRIVATE = "private"
    INTERNAL = "internal"


class NoManifestException(FileNotFoundError):
    def __init__(self, repository: "AppRepository"):
        super().__init__(
            f"`ledger_app.toml` manifest not found in repository '{repository.url}', branch '{repository.current_branch}'."
        )


class AppRepository(PyRepository.Repository):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._manifest: Manifest | None = None
        self._build_file: str | None = None
        self._build_file_path: Path | None = None
        self._branch: str = self.default_branch
        self._variant_param: str | None = None
        self._variant_values: list[str] = []

    @property
    def manifest(self) -> Manifest:
        if self._manifest is None:
            try:
                manifest = self.get_contents(MANIFEST_FILE_NAME, ref=self.current_branch)
            except GithubException as e:
                if e.status == 404:
                    raise NoManifestException(self) from e
                raise e

            # `get_contents` can return a list, but here there can only be one manifest
            assert isinstance(manifest, PyContentFile.ContentFile)
            manifest_content = manifest.decoded_content.decode()
            self._manifest = Manifest.from_string(manifest_content)
        return self._manifest

    @property
    def build_file_path(self) -> Path:
        """Path of the app build file: `Cargo.toml` (Rust), `Makefile` or `CMakeLists.txt` (C)."""
        if self.manifest.app.is_rust:
            return self.manifest.app.build_directory / "Cargo.toml"
        # For C apps, which of the candidates exists is known once fetched
        _ = self.build_file
        assert self._build_file_path is not None
        return self._build_file_path

    @property
    def build_file(self) -> str:
        """Content of the app build file (see `build_file_path`)."""
        if self._build_file is None:
            if self.manifest.app.is_rust:
                candidates = ["Cargo.toml"]
            else:
                candidates = list(C_BUILD_FILES)
            for index, name in enumerate(candidates):
                path = self.manifest.app.build_directory / name
                try:
                    # paths on Windows contain "\" which are not compatible with GitHub remote paths
                    content = self.get_contents(str(path).replace("\\", "/"), ref=self.current_branch)
                except GithubException as e:
                    if e.status == 404 and index < len(candidates) - 1:
                        continue
                    raise
                # `get_contents` can return a list, but here there can only be one build file
                assert isinstance(content, PyContentFile.ContentFile)
                self._build_file = content.decoded_content.decode()
                self._build_file_path = path
                break
        assert self._build_file is not None
        return self._build_file

    @property
    def makefile_path(self) -> Path:
        warnings.warn("`makefile_path` is deprecated, use `build_file_path` instead", DeprecationWarning, stacklevel=2)
        return self.build_file_path

    @property
    def makefile(self) -> str:
        warnings.warn("`makefile` is deprecated, use `build_file` instead", DeprecationWarning, stacklevel=2)
        return self.build_file

    @property
    def variants(self) -> list[str]:
        if not self._variant_values:
            self._set_variants()
        return self._variant_values

    @property
    def variant_param(self) -> str | None:
        if self._variant_param is None:
            self._set_variants()
        return self._variant_param

    @property
    def current_branch(self) -> str:
        return self._branch

    @current_branch.setter
    def current_branch(self, new_branch: str) -> None:
        self._branch = self.get_branch(new_branch).name
        # invalidating previously fetched info, as they may differ on another branch
        self._manifest = None
        self._build_file = None
        self._build_file_path = None
        self._variant_param = None
        self._variant_values.clear()

    def _set_variants(self) -> None:
        """Extracts the variants from the app build file.

        C apps declare them in their Makefile or CMakeLists.txt, Rust apps in their
        Cargo.toml (`self.build_file` returns the relevant file content for each).
        """
        if self.manifest.app.is_rust:
            self._set_rust_variants()
        else:
            _ = self.build_file
            if self._build_file_path is not None and self._build_file_path.name == CMAKE_BUILD_FILE:
                self._set_cmake_variants()
            else:
                self._set_makefile_variants()

        if not self._variant_values:
            # Invalid configuration, reset the name
            self._variant_param = None

    def _set_rust_variants(self) -> None:
        """Extracts the variants from the app Cargo.toml.

        Only the `default` feature (the standard build) and the features whose
        name is prefixed with `variant_` are considered app variants. Any other
        feature is a regular Cargo feature and is not a variant, ex:
        ```
        [features]
        default = ["ledger_device_sdk/nano_nbgl"]  # variant (standard build)
        debug = ["ledger_device_sdk/debug"]        # not a variant
        variant_testnet = ["ledger_device_sdk/variant_0"]  # variant
        variant_betanet = ["ledger_device_sdk/variant_1"]  # variant
        ```
        """
        try:
            cargo = tomli.loads(self.build_file)
        except tomli.TOMLDecodeError:
            return
        variants = [
            feature
            for feature in cargo.get("features", {})
            if feature == RUST_VARIANT_DEFAULT or feature.startswith(RUST_VARIANT_PREFIX)
        ]
        if variants:
            self._variant_param = RUST_VARIANT_PARAM
            self._variant_values = variants

    def _set_cmake_variants(self) -> None:
        """Extracts the variants from the app CMakeLists.txt, ex:
        ```
        ledger_app(
            VARIANT_PARAM COIN
            VARIANTS      BOL BOL_XL  # comment
        )
        ```
        The `VARIANTS` values end at the end of the line, at `VARIANT_PARAM` or at the closing parenthesis.
        Computed values (`${...}`) can not be interpreted and are ignored.
        """
        tokens = [(m.lastgroup, m.group()) for m in CMAKE_TOKEN.finditer(self.build_file) if m.lastgroup != "comment"]
        start = next(
            (
                i + 2
                for i, (kind, text) in enumerate(tokens[:-1])
                if kind == "other" and text.lower() == "ledger_app" and tokens[i + 1] == ("other", "(")
            ),
            None,
        )
        if start is None:
            return

        # Collects the arguments of the call, up to its closing parenthesis
        arguments: list[str | None] = []  # `None` is a line break
        depth = 1
        for kind, token in tokens[start:]:
            if kind == "string":
                arguments.append(token[1:-1])
            elif token == "(":
                depth += 1
            elif token == ")":
                depth -= 1
                if depth == 0:
                    break
            elif token == "\n":
                arguments.append(None)
            else:
                # An unquoted `;` separates the elements of a list
                arguments.extend(item for item in token.split(";") if item)

        param: str | None = None
        values: list[str] = []
        index = 0
        while index < len(arguments):
            keyword = arguments[index]
            index += 1
            if keyword == "VARIANT_PARAM":
                while index < len(arguments) and param is None:
                    param = arguments[index]
                    index += 1
            elif keyword == "VARIANTS":
                while index < len(arguments) and (value := arguments[index]) != "VARIANT_PARAM":
                    if value is None:
                        break
                    values.append(value)
                    index += 1

        values = [val for val in values if "${" not in val]
        if param is not None and "${" not in param and values:
            self._variant_param = param
            self._variant_values = values

    def _set_makefile_variants(self) -> None:
        """Extracts the variants from the app Makefile"""

        for line in self.build_file.splitlines():
            if "VARIANTS" in line:
                # Ex: `@echo VARIANTS COIN ACA ACA_XL`
                # Sometimes, it can be a computed value in the Makefile, ex: `@echo VARIANTS CHAIN $(SUPPORTED_CHAINS)`
                # => No solution to get them for now
                parts = line.split(" ")
                if len(parts) >= 3:
                    self._variant_param = parts[2]
                    if not parts[3].startswith("$("):
                        self._variant_values = parts[3:]
            elif "VARIANT_PARAM" in line and "=" in line:
                # There should be a single word here, ex: `VARIANT_PARAM = COIN`
                self._variant_param = line.split("=")[1].split()[0]
            elif "VARIANT_VALUES" in line and "=" in line:
                # We can have multiple values here, ex: `VARIANT_VALUES = bitcoin_testnet bitcoin`
                # Sometimes, it can be a computed value in the Makefile, ex: `VARIANT_VALUES = $(SUPPORTED_CHAINS)`
                # => No solution to get them for now
                self._variant_values = [val.strip() for val in line.split("=")[1].split() if not val.startswith("$(")]

            if self._variant_param is not None and self._variant_values:
                break
        else:
            # No variant found
            self._variant_values = []


class GitHubApps(list):
    def __init__(self, apps: list[AppRepository]):
        super().__init__([r for r in apps if r.name.startswith("app-")])

    def filter(
        self,
        name: str | None = None,
        archived: Condition = Condition.WITH,
        private: Condition = Condition.WITH,
        public: Condition = Condition.WITH,
        internal: Condition = Condition.WITH,
        legacy: Condition = Condition.WITH,
        plugin: Condition = Condition.WITH,
        only_list: list[str] | None = None,
        exclude_list: list[str] | None = None,
        sdk: list[str] | None = None,
    ) -> "GitHubApps":
        new_list: list[AppRepository] = [i for i in self]
        # only_list filtering (takes precedence on exclude_list)
        if only_list:
            new_list = [r for r in new_list if r.name in only_list]
        # exclude_list filtering
        elif exclude_list:
            new_list = [r for r in new_list if r.name not in exclude_list]
        # sdk filtering
        # archived filtering
        if archived == Condition.WITHOUT:
            new_list = [r for r in new_list if not r.archived]
        elif archived == Condition.ONLY:
            new_list = [r for r in new_list if r.archived]
        # visibility filtering: `private`, `public` and `internal` are peers, each one
        # matching a single GitHub visibility, and are combined into the allowed ones
        conditions = [
            (private, Visibility.PRIVATE),
            (public, Visibility.PUBLIC),
            (internal, Visibility.INTERNAL),
        ]
        # `ONLY` means this visibility and nothing else, hence two of them conflict
        onlys = [v for c, v in conditions if c == Condition.ONLY]
        if len(onlys) > 1:
            raise ValueError("Mutually exclusive visibility filters: " + ", ".join(f"`{v}={Condition.ONLY.name}`" for v in onlys))
        # `WITHOUT` merely discards a visibility. Discarding all three is a pointless
        # filtering rather than an error: it simply matches no repository at all.
        visibilities = set(onlys) if onlys else set(Visibility)
        for condition, visibility in conditions:
            if condition == Condition.WITHOUT:
                visibilities.discard(visibility)
        if visibilities != set(Visibility):
            new_list = [r for r in new_list if r.visibility.lower() in visibilities]
        # name filtering
        if name is not None:
            new_list = [r for r in new_list if name.lower() in r.name.lower()]
        # legacy apps filtering
        if legacy == Condition.WITHOUT:
            new_list = [r for r in new_list if "legacy" not in r.name.lower()]
        elif legacy == Condition.ONLY:
            new_list = [r for r in new_list if "legacy" in r.name.lower()]
        # plugin apps filtering
        if plugin == Condition.WITHOUT:
            new_list = [r for r in new_list if not r.name.lower().startswith(APP_PLUGIN_PREFIX)]
        elif plugin == Condition.ONLY:
            new_list = [r for r in new_list if r.name.lower().startswith(APP_PLUGIN_PREFIX)]
        if sdk is not None:
            # Check list of sdk
            sdk_list = [s.lower() for s in sdk]
            res_list = []
            for r in new_list:
                try:
                    if r.manifest.app.sdk in sdk_list:
                        res_list.append(r)
                except NoManifestException:
                    pass
            new_list = res_list

        return GitHubApps(new_list)

    def first(self, *args, **kwargs) -> AppRepository | None:
        results = self.filter(*args, **kwargs)
        return results[0] if results else None


class GitHubLedgerHQ(PyGithub):
    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._org = self.get_organization(LEDGER_ORG_NAME)
        self._apps: GitHubApps | None = None

    @property
    def apps(self) -> GitHubApps:
        if self._apps is None:
            with patch("github.Repository.Repository", AppRepository):
                self._apps = GitHubApps(cast(list[AppRepository], self._org.get_repos()))
        return self._apps

    def get_app(self, name) -> AppRepository:  # type: ignore[override]
        """
        Fetch a specific application repository on GitHub.
        The name must be exact.
        """
        assert name.startswith("app-"), f"'{name}' is not prefixed with 'app-'!"
        with patch("github.Repository.Repository", AppRepository):
            return cast(AppRepository, self._org.get_repo(name))
