# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed
- **Breaking:** Docker mode keeps all settings and passwords in one private `.env` file and no longer writes a `system.yaml`. Every installation has its own ID, containers and volumes. Installations made by earlier versions cannot be updated.
- **Breaking:** volume sizes need a `--volume-driver` that supports them.
- **Breaking:** `--mode helm` is gone. It installed Artifactory locally.
- **Breaking:** `sapo release-notes` prints links and exits with 1, because JFrog now requires a login.
- The default version is 7.111.22. The previous one, 7.111.9, has a critical vulnerability.
- The project is built and developed with uv instead of Poetry.
- Downloads match the current system, and are verified before anything is replaced.

### Fixed
- `sapo install --mode docker` works, and a repeated run updates the installation. It refuses requests that would damage data.
- Archives cannot write outside the destination, and extracting again on Windows replaces read-only files.
- Volume backups, restores and migrations report every failure. A backup that cannot be read no longer empties the volume.

## [0.1.0] - 2025-03-25

### Added
- Initial release of Sapo CLI tool
- Command to download and install JFrog Artifactory OSS
- Version listing with size and timestamp information
- Support for multiple platforms (Windows, macOS, Linux)
- Progress bars for downloads and installations
- Checksum verification for downloaded packages
- Automatic cleanup of temporary files
- Rich CLI output with colored status indicators
- Version sorting with latest versions displayed first
- Package size formatting in human-readable format

### Development
- Comprehensive test suite with 90% code coverage
- Poetry-based dependency management
- GitHub Actions CI workflow for testing and building
- Cross-platform testing on Windows, macOS, and Linux
- Documentation in README.md with installation and usage instructions
- Type hints throughout the codebase
- Linting with ruff
- Security checks with bandit and safety

[0.1.0]: https://github.com/albertocavalcante/sapo/releases/tag/v0.1.0 
