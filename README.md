# Sapo 🐸

A CLI tool for downloading and installing JFrog Artifactory OSS.

## 📑 Table of Contents
- [Overview](#overview)
- [Installation](#installation)
  - [Using pipx (Recommended)](#using-pipx-recommended-)
  - [Alternative Installation Methods](#alternative-installation-methods-)
    - [Using Docker Compose](#using-docker-compose-)
    - [Using Helm (Kubernetes)](#using-helm-kubernetes-)
    - [Using Poetry (Development)](#using-poetry-development-)
- [Usage](#usage)
  - [Basic Commands](#basic-commands)
  - [Platform-Specific Behavior](#platform-specific-behavior)
  - [Examples](#examples)
- [Development](#development)
- [Notes](#notes)

## Overview

Sapo is a command-line tool that simplifies the process of downloading and installing JFrog Artifactory OSS. It provides a user-friendly interface to manage different versions and platforms of Artifactory.

For a complete list of available Artifactory OSS versions, visit the [official JFrog releases page](https://releases.jfrog.io/artifactory/bintray-artifactory/org/artifactory/oss/jfrog-artifactory-oss/).

For detailed information about single-node installation, including prerequisites and system requirements, refer to the [official JFrog single-node installation documentation](https://jfrog.com/help/r/jfrog-installation-setup-documentation/artifactory-single-node-installation).

## Installation

You can install Sapo in several ways:

### Using pipx (Recommended)

```bash
# Build the package using Poetry
poetry build

# Install the built package using pipx
pipx install dist/sapo-0.1.0.tar.gz
```

### Alternative Installation Methods 🔧

#### Using Docker (Containerized Installation) 🐳

Sapo runs Artifactory and its PostgreSQL database with Docker Compose. It needs Docker with the Compose plugin.

```bash
# Install and start with the defaults
sapo install --mode docker

# Use another port and directory
sapo install --mode docker --port 8080 --destination ~/my-artifactory

# Keep everything in named Docker volumes
sapo install --mode docker --use-volumes

# Put volumes in empty directories that you choose
sapo install --mode docker --use-volumes --data-path /opt/artifactory/data --db-path /opt/artifactory/db

# Only write the files, to look at them first
sapo install --mode docker --no-start
```

**Where things are**

| What | Default | With `--use-volumes` |
|---|---|---|
| Artifacts, logs and configuration | directories in the destination | named volumes |
| Backups | `backup` in the destination | a volume, only with `--backup-path` or `--backup-size` |
| PostgreSQL database | a named volume | a named volume |

**Settings and passwords** are in `docker/.env` in the destination, which only you can read. To change the Java memory (2 GB by default), edit that file and run `sapo install` again with the same `--destination` and `--use-volumes`. Put other Compose changes in `docker/docker-compose.override.yml`.

**Upgrading**: run the same command with a newer `--version`. Without `--version` and `--port`, an existing installation keeps the ones it has. sapo refuses an older version, and a change between directories and volumes, because the data would not match. A new installation never uses a directory that already has files in it.

**Backups** need `docker/.env` and the `etc` directory or volume as well as the data: without them, the database cannot be opened. Stop Artifactory first with `docker compose stop`.

**Several installations** can run side by side with a different `--destination` and `--port`. You can move the directory of an installation: run `sapo install` for its new place afterwards. Directories that you chose with options such as `--data-path` must stay where they are. Do not copy it, because the copy would use the same database.

**Volume sizes**: options such as `--data-size` need a `--volume-driver` that supports them. Docker's default driver does not limit sizes, so sapo rejects them there.

Use the `sapo volume` commands to back up, restore and move volumes.

#### Using Helm (Kubernetes) 🎮
For Kubernetes environments, you can install Artifactory using the official JFrog Helm chart. This method is ideal for container orchestration and provides additional features like automatic scaling and high availability. For detailed instructions, see the [official JFrog Helm chart documentation](https://github.com/jfrog/charts/tree/master/stable/artifactory-oss).

#### Using Poetry (Development) 🛠️

```bash
poetry install
```

After installation, you can use the CLI in one of these ways:

1. Activate the Poetry environment (if using Poetry):
```bash
# Using Poetry 2.0.0+
poetry env use python
poetry env activate

# Or if you prefer the shell plugin
poetry self add poetry-plugin-shell
poetry shell

# For fish shell users
source ~/.cache/pypoetry/virtualenvs/sapo-*/bin/activate.fish
```

2. Use Poetry run (if using Poetry):
```bash
poetry run sapo --help
```

3. Use the full path to the virtual environment (if using Poetry):
```bash
# On macOS/Linux
~/.cache/pypoetry/virtualenvs/sapo-*/bin/sapo --help

# On Windows
%APPDATA%\pypoetry\virtualenvs\sapo-*\Scripts\sapo --help
```

The recommended approach is to use pipx installation as it:
- Creates an isolated environment for the tool
- Prevents conflicts with other Python packages
- Makes the `sapo` command available system-wide
- Follows best practices for CLI tool installation

## Usage

### Basic Commands

#### Show Help 📚
```bash
# Show general help
sapo

# Show help for a specific command
sapo install --help
sapo versions --help
sapo info --help
```

#### List Available Versions 📋
```bash
# Show the 10 most recent versions (default)
sapo versions

# Show the last 5 versions
sapo versions --limit 5

# Show all available versions
sapo versions --limit 0
```

#### Install Artifactory ⚙️
```bash
# Install the default version (7.111.22) locally
sapo install

# Install a specific version
sapo install --version 7.111.4

# Install for a different platform
sapo install --platform linux

# Install with custom destination
sapo install --destination /path/to/destination

# Keep the downloaded archive
sapo install --keep

# Install using Docker (recommended for production)
sapo install --mode docker

# Install Docker with custom port
sapo install --mode docker --port 8080
```

#### Show Installation Information ℹ️
```bash
# Show info for the default version
sapo info

# Show info for a specific version
sapo info --version 7.111.4
```

### Platform-Specific Behavior

#### Default Installation Paths 🗂️
- **Windows**: `%USERPROFILE%\AppData\Local\Programs\Artifactory`
- **macOS/Linux**: `~/dev/tools`

#### Package Formats 📦
- **Windows**: `.zip` archives
- **macOS/Linux**: `.tar.gz` archives

### Examples

#### Complete Installation Process
```bash
# 1. Check available versions
sapo versions

# 2. Get information about a specific version
sapo info --version 7.111.22

# 3. Install the version locally
sapo install --version 7.111.22 --keep

# 4. Or install with Docker for production
sapo install --mode docker --version 7.111.22
```

#### Development Setup 💻
```bash
# Local development with custom path
sapo install --version 7.111.22 --destination ~/projects/artifactory-dev --keep

# Docker development with custom port
sapo install --mode docker --port 8080 --destination ~/dev/artifactory
```

#### Production Docker Setup 🐳
```bash
# Named volumes on another port
sapo install --mode docker --use-volumes --port 8080

# Production with host path mounting and backup
sapo install --mode docker --use-volumes \
  --data-path /opt/artifactory/data \
  --logs-path /var/log/artifactory \
  --backup-path /opt/artifactory/backup \
  --db-path /opt/artifactory/db
```

#### Cross-Platform Installation 🌐
```bash
# Install Linux version on macOS
sapo install --version 7.111.22 --platform linux

# Install Windows version on macOS
sapo install --version 7.111.22 --platform windows
```

## Development

### Prerequisites
- Python 3.13 or above
- Poetry >=2.0.0

### Setup
1. Clone the repository
2. Install dependencies:
```bash
poetry install
```

### Running Tests
```bash
poetry run pytest
```

## Notes

- The `versions` command shows the most recent versions by default (10) to avoid long loading times
- Use `--limit 0` with the `versions` command to see all available versions
- The `--keep` flag is useful when you want to inspect the downloaded archive
- Platform-specific paths are automatically selected based on your operating system

## Contributing

1. Fork the repository
2. Create your feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add some amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
