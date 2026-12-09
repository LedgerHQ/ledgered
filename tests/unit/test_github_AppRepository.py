from pathlib import Path
from unittest import TestCase
from unittest.mock import MagicMock, PropertyMock, patch

from github import ContentFile as PyContentFile
from github.GithubException import GithubException, UnknownObjectException

from ledgered.github import AppRepository, NoManifestException
from ledgered.manifest import MANIFEST_FILE_NAME

from . import TEST_MANIFEST_DIRECTORY

DEFAULT_BRANCH = "main"


def make_repo() -> AppRepository:
    requester = MagicMock()
    requester.base_url = "https://api.github.com"
    url = f"{requester.base_url}/repos/LedgerHQ/app-foo"
    return AppRepository(requester, {}, {"default_branch": DEFAULT_BRANCH, "url": url})


def make_content(content: str) -> PyContentFile.ContentFile:
    file = MagicMock(spec=PyContentFile.ContentFile)
    file.decoded_content = content.encode()
    return file


class TestAppRepository(TestCase):
    def _set_makefile(self, content: str) -> None:
        makefile_patch = patch.object(AppRepository, "build_file", new_callable=PropertyMock, return_value=content)
        makefile_patch.start()
        self.addCleanup(makefile_patch.stop)

    def _get_repo(self, is_rust: bool) -> AppRepository:
        app_repo = make_repo()
        # `_set_variants` dispatches on the app language, so the manifest must be
        # mocked to avoid a real network fetch.
        manifest_patch = patch.object(AppRepository, "manifest", new_callable=PropertyMock)
        manifest = manifest_patch.start()
        manifest.return_value.app.is_rust = is_rust
        self.addCleanup(manifest_patch.stop)
        return app_repo

    def test__set_variants_VARIANTS(self):
        param = "COIN"
        coins = ["COIN1", "COIN2"]
        self._set_makefile(f"@echo VARIANTS {param} {' '.join(coins)}")
        app_repo = self._get_repo(is_rust=False)
        self.assertIsNone(app_repo._variant_param)
        self.assertListEqual(app_repo._variant_values, [])

        self.assertIsNone(app_repo._set_variants())

        self.assertEqual(app_repo._variant_param, param)
        self.assertListEqual(app_repo._variant_values, coins)

    def test__set_variants_VARIANTS_variable(self):
        param = "COIN"
        self._set_makefile(f"@echo VARIANTS {param} $(COINS)")
        app_repo = self._get_repo(is_rust=False)
        self.assertIsNone(app_repo._variant_param)
        self.assertListEqual(app_repo._variant_values, [])

        self.assertIsNone(app_repo._set_variants())

        # `$(COIN)` can not be interpreted from Ledgered, so the variants can not be parsed
        self.assertIsNone(app_repo._variant_param)
        self.assertListEqual(app_repo._variant_values, [])

    def test__set_variants_standard(self):
        param = "COIN"
        coins = ["COIN1", "COIN2"]
        self._set_makefile(f"VARIANT_PARAM={param}\nVARIANT_VALUES = {' '.join(coins)}")
        app_repo = self._get_repo(is_rust=False)
        self.assertIsNone(app_repo._variant_param)
        self.assertListEqual(app_repo._variant_values, [])

        self.assertIsNone(app_repo._set_variants())

        self.assertEqual(app_repo._variant_param, param)
        self.assertListEqual(app_repo._variant_values, coins)

    def test__set_variants_standard_variable(self):
        param = "COIN"
        self._set_makefile(f"VARIANT_PARAM= {param}\nVARIANT_VALUES = $(COINS)")
        app_repo = self._get_repo(is_rust=False)
        self.assertIsNone(app_repo._variant_param)
        self.assertListEqual(app_repo._variant_values, [])

        self.assertIsNone(app_repo._set_variants())

        # `$(COIN)` can not be interpreted from Ledgered, so the variants can not be parsed
        self.assertIsNone(app_repo._variant_param)
        self.assertListEqual(app_repo._variant_values, [])

    def test__set_variants_rust(self):
        # Standard build uses the binary/package name; `variant_`-prefixed
        # features append `<bin_name>-<suffix>`, and other features are ignored.
        self._set_makefile(
            "[package]\n"
            'name = "app-boilerplate-rust"\n'
            "\n"
            "[features]\n"
            'default = ["ledger_device_sdk/nano_nbgl"]\n'
            'debug = ["ledger_device_sdk/debug"]\n'
            'variant_testnet = ["ledger_device_sdk/variant_0"]\n'
            'variant_betanet = ["ledger_device_sdk/variant_1"]\n'
        )
        app_repo = self._get_repo(is_rust=True)
        self.assertIsNone(app_repo._variant_param)
        self.assertListEqual(app_repo._variant_values, [])

        self.assertIsNone(app_repo._set_variants())

        self.assertEqual(app_repo._variant_param, "--features")
        self.assertListEqual(
            app_repo._variant_values,
            ["app-boilerplate-rust", "app-boilerplate-rust-testnet", "app-boilerplate-rust-betanet"],
        )

    def test__set_variants_rust_explicit_bin_name(self):
        # Explicit [[bin]] name takes precedence over [package].name.
        self._set_makefile(
            "[package]\n"
            'name = "pkg-name"\n'
            "\n"
            "[[bin]]\n"
            'name = "sui"\n'
            'path = "bin-src/main.rs"\n'
            "\n"
            "[features]\n"
            'variant_testnet = ["ledger_device_sdk/variant_0"]\n'
        )
        app_repo = self._get_repo(is_rust=True)

        self.assertIsNone(app_repo._set_variants())

        self.assertEqual(app_repo._variant_param, "--features")
        self.assertListEqual(app_repo._variant_values, ["sui", "sui-testnet"])

    def test__set_variants_rust_no_feature(self):
        self._set_makefile('[package]\nname = "app-boilerplate-rust"\n')
        app_repo = self._get_repo(is_rust=True)

        self.assertIsNone(app_repo._set_variants())

        self.assertEqual(app_repo._variant_param, "--features")
        self.assertListEqual(app_repo._variant_values, ["app-boilerplate-rust"])

    def test__set_variants_rust_invalid_toml(self):
        self._set_makefile("not [ valid toml")
        app_repo = self._get_repo(is_rust=True)

        self.assertIsNone(app_repo._set_variants())

        self.assertIsNone(app_repo._variant_param)
        self.assertListEqual(app_repo._variant_values, [])

    def test__set_variants_rust_no_package(self):
        # Virtual workspace manifest without [package] or [[bin]] has no variants.
        self._set_makefile('[workspace]\nmembers = ["app"]\n')
        app_repo = self._get_repo(is_rust=True)

        self.assertIsNone(app_repo._set_variants())

        self.assertIsNone(app_repo._variant_param)
        self.assertListEqual(app_repo._variant_values, [])

    def test__set_variants_rust_no_variant_feature(self):
        # Non-variant features are ignored, leaving only the standard build.
        self._set_makefile(
            "[package]\n"
            'name = "app-boilerplate-rust"\n'
            "\n"
            "[features]\n"
            'debug = ["ledger_device_sdk/debug"]\n'
            'pending_review_screen = ["ledger_device_sdk/pending_review_screen"]\n'
        )
        app_repo = self._get_repo(is_rust=True)

        self.assertIsNone(app_repo._set_variants())

        self.assertEqual(app_repo._variant_param, "--features")
        self.assertListEqual(app_repo._variant_values, ["app-boilerplate-rust"])


class TestAppRepositoryContents(TestCase):
    def setUp(self):
        self.repo = make_repo()
        self.repo.get_contents = MagicMock()
        self.repo.get_branch = MagicMock()
        self.manifest_content = (TEST_MANIFEST_DIRECTORY / MANIFEST_FILE_NAME).read_text()

    def test_manifest(self):
        self.repo.get_contents.return_value = make_content(self.manifest_content)

        self.assertEqual(self.repo.manifest.app.sdk, "rust")
        self.repo.get_contents.assert_called_once_with(MANIFEST_FILE_NAME, ref=DEFAULT_BRANCH)

    def test_manifest_cached(self):
        self.repo.get_contents.return_value = make_content(self.manifest_content)

        self.assertIs(self.repo.manifest, self.repo.manifest)
        self.repo.get_contents.assert_called_once()

    def test_manifest_not_found(self):
        for exception in (GithubException, UnknownObjectException):
            with self.subTest(exception=exception):
                self.repo.get_contents.side_effect = exception(404)
                with self.assertRaises(NoManifestException):
                    _ = self.repo.manifest

    def test_manifest_other_error(self):
        for exception in (GithubException, UnknownObjectException):
            with self.subTest(exception=exception):
                self.repo.get_contents.side_effect = exception(500)
                with self.assertRaises(exception) as error:
                    _ = self.repo.manifest
                self.assertNotIsInstance(error.exception, NoManifestException)

    def _mock_manifest(self, is_rust: bool, build_directory: Path) -> None:
        manifest_patch = patch.object(AppRepository, "manifest", new_callable=PropertyMock)
        manifest = manifest_patch.start()
        manifest.return_value.app.is_rust = is_rust
        manifest.return_value.app.build_directory = build_directory
        self.addCleanup(manifest_patch.stop)

    def test_build_file_path_c(self):
        self._mock_manifest(is_rust=False, build_directory=Path("app"))
        self.repo.get_contents.return_value = make_content("")
        self.assertEqual(self.repo.build_file_path, Path("app/Makefile"))
        self.assertEqual(self.repo.build_system, "Makefile")

    def test_build_file_path_cmake(self):
        self._mock_manifest(is_rust=False, build_directory=Path("app"))
        self.repo.get_contents.side_effect = [make_content("ledger_app()")]
        self.assertEqual(self.repo.build_file_path, Path("app/CMakeLists.txt"))
        self.assertEqual(self.repo.build_system, "cmake")

    def test_build_file_path_rust(self):
        self._mock_manifest(is_rust=True, build_directory=Path("app"))
        self.assertEqual(self.repo.build_file_path, Path("app/Cargo.toml"))
        self.assertEqual(self.repo.build_system, "cargo")

    def test_build_file(self):
        self._mock_manifest(is_rust=False, build_directory=Path("some/dir"))
        self.repo.get_contents.side_effect = [UnknownObjectException(404), make_content("some makefile")]

        self.assertEqual(self.repo.build_file, "some makefile")
        self.assertEqual(self.repo.build_file, "some makefile")
        self.assertListEqual(
            [c.args[0] for c in self.repo.get_contents.call_args_list],
            ["some/dir/CMakeLists.txt", "some/dir/Makefile"],
        )

    def test_build_file_cmake(self):
        self._mock_manifest(is_rust=False, build_directory=Path("some/dir"))
        self.repo.get_contents.side_effect = [make_content("ledger_app(NAME Demo)")]

        self.assertEqual(self.repo.build_file, "ledger_app(NAME Demo)")
        self.repo.get_contents.assert_called_once_with("some/dir/CMakeLists.txt", ref=DEFAULT_BRANCH)

    def test_build_file_cmake_without_ledger_app(self):
        self._mock_manifest(is_rust=False, build_directory=Path("app"))
        self.repo.get_contents.side_effect = [make_content("project(foo)"), make_content("makefile")]

        self.assertEqual(self.repo.build_file, "makefile")
        self.assertEqual(self.repo.build_file_path, Path("app/Makefile"))

    def test_build_file_cmake_without_ledger_app_nor_makefile(self):
        self._mock_manifest(is_rust=False, build_directory=Path("app"))
        self.repo.get_contents.side_effect = [make_content("project(foo)"), GithubException(404)]

        with self.assertRaises(GithubException):
            _ = self.repo.build_file

    def test_build_file_cmake_and_makefile(self):
        self._mock_manifest(is_rust=False, build_directory=Path("app"))
        self.repo.get_contents.side_effect = [make_content("ledger_app()"), make_content("makefile")]

        self.assertEqual(self.repo.build_file_path, Path("app/CMakeLists.txt"))
        self.repo.get_contents.assert_called_once()

    def test_build_file_not_found(self):
        self._mock_manifest(is_rust=False, build_directory=Path(""))
        self.repo.get_contents.side_effect = GithubException(404)
        with self.assertRaises(GithubException):
            _ = self.repo.build_file
        self.assertEqual(self.repo.get_contents.call_count, 2)

    def test_build_file_other_error(self):
        self._mock_manifest(is_rust=False, build_directory=Path(""))
        self.repo.get_contents.side_effect = GithubException(500)
        with self.assertRaises(GithubException):
            _ = self.repo.build_file
        self.repo.get_contents.assert_called_once()

    def test_build_file_windows_path(self):
        self._mock_manifest(is_rust=False, build_directory=MagicMock())
        path = MagicMock()
        path.__str__.return_value = "some\\dir\\Makefile"
        self.repo.manifest.app.build_directory.__truediv__.return_value = path
        self.repo.get_contents.return_value = make_content("ledger_app()")
        _ = self.repo.build_file
        self.repo.get_contents.assert_called_once_with("some/dir/Makefile", ref=DEFAULT_BRANCH)

    def test_makefile_deprecated(self):
        self._mock_manifest(is_rust=False, build_directory=Path("app"))
        self.repo.get_contents.return_value = make_content("content")
        with self.assertWarns(DeprecationWarning):
            self.assertEqual(self.repo.makefile, "content")
        with self.assertWarns(DeprecationWarning):
            self.assertEqual(self.repo.makefile_path, Path("app/Makefile"))

    def _set_cmake_repo(self, content: str) -> None:
        self._mock_manifest(is_rust=False, build_directory=Path(""))
        self.repo.get_contents.side_effect = [make_content(content)]

    def test_cmake_variants(self):
        self._set_cmake_repo("ledger_app(\n  VARIANT_PARAM COIN  # the param\n  VARIANTS A B_XL\n)\n")
        self.assertEqual(self.repo.variant_param, "COIN")
        self.assertListEqual(self.repo.variants, ["A", "B_XL"])

    def test_cmake_variants_commented_out(self):
        self._set_cmake_repo("ledger_app(\n  # VARIANT_PARAM COIN\n  # VARIANTS A\n)\n")
        self.assertIsNone(self.repo.variant_param)
        self.assertListEqual(self.repo.variants, [])

    def test_cmake_variants_variable(self):
        self._set_cmake_repo("ledger_app(\n  VARIANT_PARAM COIN\n  VARIANTS ${COINS}\n)\n")
        self.assertListEqual(self.repo.variants, [])
        self.assertIsNone(self.repo.variant_param)

    def test_cmake_variants_single_line(self):
        self._set_cmake_repo("ledger_app(CURVES secp256k1 NAME MyApp VARIANT_PARAM COIN VARIANTS A B)")
        self.assertEqual(self.repo.variant_param, "COIN")
        self.assertListEqual(self.repo.variants, ["A", "B"])

    def test_cmake_variants_end_of_line(self):
        self._set_cmake_repo("ledger_app(\n  VARIANTS A B\n  C\n  NAME Demo\n  VARIANT_PARAM\n  COIN\n)\n")
        self.assertEqual(self.repo.variant_param, "COIN")
        self.assertListEqual(self.repo.variants, ["A", "B"])

    def test_cmake_variants_bracket_comment(self):
        self._set_cmake_repo(
            "#[[ ledger_app(\n  VARIANT_PARAM OLD\n  VARIANTS X\n) ]]\n"
            "#[==[ VARIANTS Y ]==]\n"
            "ledger_app(\n  VARIANT_PARAM COIN\n  VARIANTS A\n)\n"
        )
        self.assertEqual(self.repo.variant_param, "COIN")
        self.assertListEqual(self.repo.variants, ["A"])

    def test_cmake_variants_empty(self):
        self._set_cmake_repo("ledger_app(\n  VARIANT_PARAM COIN\n  VARIANTS # none\n  NAME Demo\n)\n")
        self.assertIsNone(self.repo.variant_param)
        self.assertListEqual(self.repo.variants, [])

    def test_cmake_variants_quoted(self):
        self._set_cmake_repo('ledger_app(VARIANT_PARAM "COIN" VARIANTS "A" B)')
        self.assertEqual(self.repo.variant_param, "COIN")
        self.assertListEqual(self.repo.variants, ["A", "B"])

    def test_cmake_variants_list(self):
        self._set_cmake_repo("ledger_app(VARIANT_PARAM COIN VARIANTS A;B C)")
        self.assertListEqual(self.repo.variants, ["A", "B", "C"])

    def test_cmake_variants_hash_in_string(self):
        self._set_cmake_repo('ledger_app(\n  NAME "App #1"\n  VARIANT_PARAM "COIN"\n  VARIANTS A B\n)\n')
        self.assertEqual(self.repo.variant_param, "COIN")
        self.assertListEqual(self.repo.variants, ["A", "B"])

    def test_cmake_variants_reversed_order(self):
        self._set_cmake_repo("ledger_app(NAME Demo VARIANTS A B VARIANT_PARAM COIN)")
        self.assertEqual(self.repo.variant_param, "COIN")
        self.assertListEqual(self.repo.variants, ["A", "B"])

    def test_cmake_variants_call_in_string(self):
        self._set_cmake_repo('message("ledger_app(")\nLedger_App(VARIANT_PARAM COIN VARIANTS A)')
        self.assertListEqual(self.repo.variants, ["A"])

    def test_cmake_variants_no_call_uses_makefile(self):
        self._mock_manifest(is_rust=False, build_directory=Path(""))
        self.repo.get_contents.side_effect = [
            make_content("project(foo)\nset(VARIANTS A)\n"),
            make_content("VARIANT_PARAM=COIN\nVARIANT_VALUES = A B"),
        ]
        self.assertEqual(self.repo.variant_param, "COIN")
        self.assertListEqual(self.repo.variants, ["A", "B"])

    def test_cmake_variants_nested_parenthesis(self):
        self._set_cmake_repo("ledger_app(VARIANT_PARAM COIN VARIANTS A\n PERMISSIONS (X) NAME Demo)")
        self.assertEqual(self.repo.variant_param, "COIN")
        self.assertListEqual(self.repo.variants, ["A"])

    def test_cmake_variants_boilerplate(self):
        self._set_cmake_repo((TEST_MANIFEST_DIRECTORY / "CMakeLists.txt").read_text())
        self.assertEqual(self.repo.variant_param, "COIN")
        self.assertListEqual(self.repo.variants, ["BOL"])

    def test_variant_param_triggers_parsing(self):
        self._mock_manifest(is_rust=False, build_directory=Path(""))
        self.repo.get_contents.return_value = make_content("VARIANT_PARAM=COIN\nVARIANT_VALUES = A B")

        self.assertEqual(self.repo.variant_param, "COIN")
        self.assertListEqual(self.repo.variants, ["A", "B"])

    def test_current_branch(self):
        self.assertEqual(self.repo.current_branch, DEFAULT_BRANCH)
        self.repo.get_branch.return_value.name = "develop"

        self.repo.current_branch = "develop"

        self.repo.get_branch.assert_called_once_with("develop")
        self.assertEqual(self.repo.current_branch, "develop")

    def test_current_branch_invalidates_cache(self):
        self._mock_manifest(is_rust=False, build_directory=Path(""))
        self.repo.get_contents.return_value = make_content("VARIANT_PARAM=COIN\nVARIANT_VALUES = A B")
        self.assertListEqual(self.repo.variants, ["A", "B"])
        self.repo._manifest = MagicMock()

        self.repo.get_branch.return_value.name = "develop"
        self.repo.current_branch = "develop"

        self.assertIsNone(self.repo._manifest)
        self.assertIsNone(self.repo._build_file)
        self.assertIsNone(self.repo._build_file_path)
        self.assertIsNone(self.repo._variant_param)
        self.assertListEqual(self.repo._variant_values, [])

        self.repo.get_contents.return_value = make_content("VARIANT_PARAM=OTHER\nVARIANT_VALUES = C")
        self.assertEqual(self.repo.variant_param, "OTHER")
        self.assertListEqual(self.repo.variants, ["C"])
        self.repo.get_contents.assert_called_with("Makefile", ref="develop")
