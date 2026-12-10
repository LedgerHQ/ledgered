# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.23.0]

### Changed

- Devices: the 'atom' device is renamed 'apollo' (`DeviceType.APOLLO`); the 'atom' name is no longer available

## [0.22.0]

### Added

- Devices: new 'atom' device (1080x2392, touchable), 'apollo' in the SDK and the manifest

## [0.21.0]

### Added

- `ledger-manifest --get-build-system`: outputs the app build system (`cmake`, `Makefile` or `cargo`)
- `Manifest.build_file`, `Manifest.build_system` and `AppRepository.build_system`

### Deprecated

- Manifest: `[metadata]` `author` and `copyright` are ignored (with a warning), they belong to the CMake `ledger_app()` call

## [0.20.0]

### Changed

- `AppRepository.variants`: Rust app variants now use the binary name (`[[bin]][0].name`, falling back to `[package].name`) for the standard build and `<bin_name>-<suffix>` for `variant_<suffix>` features instead of `"default"` and raw feature names

## [0.19.0]

### Added

- Manifest: optional `[metadata]` `copyright` field

## [0.18.0]

### Added

- `AppRepository`: C apps built with a `CMakeLists.txt` calling `ledger_app()` are supported (looked up before the `Makefile`); variants are read from its `VARIANT_PARAM` / `VARIANTS` arguments
- `AppRepository.build_file` and `AppRepository.build_file_path`

### Changed

- Manifest `check` and CLI accept a `CMakeLists.txt` calling `ledger_app()` as the build file of a C app

### Deprecated

- `AppRepository.makefile` and `AppRepository.makefile_path`, use `build_file` and `build_file_path`

## [0.17.0]

### Added

- Manifest: optional `[metadata]` section (`author` and `contact` required, `publisher`, `support_url` and `compatible_wallets` optional)

### Changed

- Documentation merged into the `README.md` (`doc/` directory removed)
- Unit tests no longer reach GitHub, and coverage is printed in the CI logs

## [0.16.0] - 2026-09-10

### Added

- `GitHubApps.filter`: `public` and `internal` conditions, peers of the existing `private` one

### Changed

- `GitHubApps.filter`: `private` now matches the `private` GitHub visibility strictly. Internal repositories, which the API also flags as private, are no longer matched by `private=Condition.ONLY`; use `public=Condition.WITHOUT` to get both

## [0.15.0] - 2026-06-23

### Added

- Variants support for Rust apps

## [0.14.1] - 2026-04-16

### Changed

- Deploying to jfrog only.

## [0.14.0] - 2025-12-03

### Added

- Add `ledger.app_flags` section extraction from app.elf

## [0.13.0] - 2025-11-24

### Fixed

- `output_pytest_directories` will now output a list of name / keys

## [0.12.3] - 2025-11-06

### Fixed

- Fix `output_pytest_directories` option for v2 manifests

## [0.12.2] - 2025-07-21

### Fixed

- Fix `output_pytest_directories` option for legacy manifests

## [0.12.1] - 2025-07-15

### Fixed

- Keep `-otp` backward compatible

## [0.12.0] - 2025-05-26

### Added

- Manifest v2 support
- Manage several tests directories in app's Manifest v2 `ledger_app.toml`

## [0.11.1] - 2025-06-05

### Fixed

- Handle GithubException when getting manifest file content.

## [0.11.0] - 2025-05-15

### Added

- Added two new targets : 'apex_p' and 'apex_m'.

## [0.10.1] - 2025-05-14

### Fixed

- Parsing 'nanos+' in manifests now returns 'nanosp', which is breaking when this name is used to
  gather a SDK tag.
  Added a specific "sdk_name" field in the JSON / `Device` to be returned when parsing the manifest,
  to get back the previous, 0.9.1- behavior.

## [0.10.0] - 2025-05-09

### Added

- Added `devices` module, declaring Ledger devices as class / enum, dynamically generated from a
  JSON configuration file. This should enable to add new devices more easily, and device
  characteristics are now reachable from a centralized place.

## [0.9.1] - 2025-03-26

### Fixed

- Issue with `variant_values` when computed from a Makefile variable

## [0.9.0] - 2025-03-25

### Added

- `ledger-manifest`: new `--token` argument, allowing to provide a PAT to evade GitHub API
  limitations when parsing remote manifest (with the `--url` argument).
- New _property_ to get more info for variants: `variant_param`
- New filtering options:
  - `legacy`: to select or not the Apps whose name contains _legacy_ in their name (disabled by default)
  - `plugin`: to select or not the Apps whose name starts by _app-plugin-_ (disabled by default)
  - `only_list`: to select only a predefined list of Apps
  - `exclude_list`: to exclude a predefined list of Apps
  - `sdk`: to filter apps, based on their SDK (C or Rust)

## [0.8.0] - 2025-03-06

### Added

- `ledger-manifest`: new `--url` argument allows to parse manifest from an application GH repository
  rather than a local file.

### Changed

- Package tested & published on Python3.12 and 3.13. Python 3.8 support is dropped.

## [0.7.1] - 2024-04-30

### Fixed

- Clean error management when there is not `ledger_app.toml` manifest to access to on a given
  repository/branch.

## [0.7.0] - 2024-04-12

### Added

- Added wrapper around GitHub API to ease manipulating Ledger application repositories.

## [0.6.3] - 2024-03-26

### Fixed

- `ledger-binary`: NanoS SDK has a unique `target_version` section.

## [0.6.2] - 2024-03-26

### Fixed

- `ledger-binary`: Striping occasional trailing newlines in metadata content.

## [0.6.1] - 2024-03-26

### Fixed

- `ledger-binary`: Adding Rust application specific metadata sections.

## [0.6.0] - 2024-03-26

### Added

- `ledger-binary`: Adding an utilitary to parse embedded application ELF file metadatas.

### Changed

- Renamed 'Europa' with official product name 'Flex'

## [0.5.0] - 2024-03-11

### Added

- `ledger-manifest`: "Europa" is now a valid `app.devices` value.

### Removed

- BREAKING: removing references to `LegacyManifest` and `RepoManifest`. Only `Manifest` is to be
  used from now on.

## [0.4.1] - 2024-02-22

### Fixed

- Fix handling of None value of tests.pytest_directory and tests.unit_directory

## [0.4.0] - 2024-02-22

### Added

- Dedicated logger for the `manifest` subpackage.
- `manifest` can now manage `use_cases` and `tests.dependencies`
- outputs can be JSONified

### Changed

- BREAKING: moving the `utils/manifest.py` module into its own `manifest/` subpackage.

## [0.3.0] - 2023-10-30

### Added

- `utils/manifest.py`: RepoManifest now has a `.from_path` method which returns either a `Manifest`
  or a `LegacyManifest`.

### Changed

- `utils/manifest.py`: LegacyManifest now has a `.from_path` method which mimics its initializer
  previous behavior. The initializer signature has changed.

## [0.2.1] - 2023-10-20

### Fixed

- `ledger-manifest`: typo `test` instead of `tests` was leading to runtime AttributeError.

## [0.2.0] - 2023-10-19

### Changed

- `ledger-manifest`: devices are output as a list "[...]" rather than a set "{...}" for easier
  reusability.

## [0.1.0] - 2023-10-17

### Added

- `ledgered` library Python package
- Application 'ledger_app.toml' manifest parser utilitary
