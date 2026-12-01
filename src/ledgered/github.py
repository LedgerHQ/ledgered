import shlex
from enum import IntEnum, StrEnum, auto
from pathlib import Path
from typing import cast
from unittest.mock import patch

import tomli
from github import ContentFile as PyContentFile
from github import Github as PyGithub
from github import Repository as PyRepository
from github.GithubException import GithubException, UnknownObjectException

from ledgered.manifest import MANIFEST_FILE_NAME, Manifest
from ledgered.manifest.build_system import (
    CARGO_FILE_NAME,
    CMAKE_FILE_NAME,
    MAKE_FILE_NAME,
    cmake_app_arguments,
    is_cmake_app,
)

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

# Keywords of the SDK `ledger_app()` CMake function, which end a multi-valued argument list.
CMAKE_LEDGER_APP_KEYWORDS = frozenset(
    {
        "NAME",
        "COPYRIGHT",
        "VARIANT_PARAM",
        "VARIANTS",
        "GLYPHS_DIR",
        "ICON_HOME_NANO",
        "ICON_NANOX",
        "ICON_NANOS2",
        "ICON_STAX",
        "ICON_FLEX",
        "ICON_APEX_P",
        "ICON_APEX_M",
        "CUSTOM_APP_FLAGS",
        "APP_STORAGE_SIZE",
        "PERMISSIONS",
        "FEATURES",
        "DISABLE",
        "EXCLUDE_SOURCES",
        "INCLUDE_DIRS",
        "CURVES",
        "PATHS",
    }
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
        self._makefile: str | None = None
        self._cmake: bool | None = None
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
    def makefile_path(self) -> Path:
        location = self.manifest.app.build_directory
        if self.manifest.app.is_rust:
            location /= CARGO_FILE_NAME
        elif self._is_cmake():
            location /= CMAKE_FILE_NAME
        else:
            location /= MAKE_FILE_NAME
        return location

    @property
    def makefile(self) -> str:
        """Content of the app build file: Makefile, CMakeLists.txt or Cargo.toml"""
        path = self.makefile_path
        if self._makefile is None:
            self._makefile = self._get_file_content(path)
        return self._makefile

    def _get_file_content(self, path: Path) -> str:
        # paths on Windows contain "\" which are not compatible with GitHub remote paths
        content = self.get_contents(str(path).replace("\\", "/"), ref=self.current_branch)
        # `get_contents` can return a list, but here there can only be one Makefile / CMakeLists.txt / Cargo.toml
        assert isinstance(content, PyContentFile.ContentFile)
        return content.decoded_content.decode()

    def _is_cmake(self) -> bool:
        """Whether the C app builds with the SDK CMake `ledger_app()`, instead of a Makefile"""
        if self._cmake is None:
            self._cmake = False
            try:
                content = self._get_file_content(self.manifest.app.build_directory / CMAKE_FILE_NAME)
            except UnknownObjectException:
                return False
            if is_cmake_app(content):
                self._cmake = True
                self._makefile = content
        return self._cmake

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
        self._makefile = None
        self._cmake = None
        self._variant_param = None
        self._variant_values.clear()

    def _set_variants(self) -> None:
        """Extracts the variants from the app build file.

        C apps declare them in their Makefile or their CMakeLists.txt, Rust apps in their Cargo.toml
        (`self.makefile` returns the relevant file content for each).
        """
        if self.manifest.app.is_rust:
            self._set_rust_variants()
        elif is_cmake_app(self.makefile):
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
            cargo = tomli.loads(self.makefile)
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
        """Extracts the variants from the `ledger_app()` call of the app CMakeLists.txt"""
        arguments = cmake_app_arguments(self.makefile)
        if arguments is None:
            return
        try:
            tokens = shlex.split(arguments, comments=True)
        except ValueError:
            return

        for index, token in enumerate(tokens):
            if token == "VARIANT_PARAM" and index + 1 < len(tokens):
                self._variant_param = tokens[index + 1].rstrip(")")
            elif token == "VARIANTS":
                values = []
                for value in tokens[index + 1 :]:
                    if value in CMAKE_LEDGER_APP_KEYWORDS:
                        break
                    end = value.endswith(")")
                    value = value.rstrip(")")
                    if value:
                        values.append(value)
                    if end:
                        break
                if not any(value.startswith("${") for value in values):
                    self._variant_values = values

        if self._variant_param is None or not self._variant_values:
            self._variant_param = None
            self._variant_values = []

    def _set_makefile_variants(self) -> None:
        """Extracts the variants from the app Makefile"""

        for line in self.makefile.splitlines():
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
