# Sapo 🐸

Sapo downloads and installs [JFrog Artifactory OSS](https://jfrog.com/community/open-source/), on your computer or in Docker.

## Contents

- [Installation](#installation)
- [Quick start](#quick-start)
- [Run Artifactory in Docker](#run-artifactory-in-docker)
- [Install Artifactory locally](#install-artifactory-locally)
- [Development](#development)
- [License](#license)

More: [user guide](docs/user-guide/README.md) with the commands and options, [troubleshooting](docs/troubleshooting/artifactory-oss-issues.md), [changelog](CHANGELOG.md).

## Installation

You need [uv](https://docs.astral.sh/uv/), which also brings Python when you have no suitable version.

```bash
uv tool install git+https://github.com/albertocavalcante/sapo.git
```

[pipx](https://pipx.pypa.io) works too: `pipx install --python python3.13 git+https://github.com/albertocavalcante/sapo.git`.

> [!WARNING]
> Do not install `sapo` from PyPI. That name on PyPI belongs to a different project.

## Quick start

```bash
# See which versions exist
sapo releases

# Run Artifactory with its database in Docker
sapo install --mode docker
```

Then open http://localhost:8082/ui/, sign in as `admin` with the password `password`, and change it.

## Run Artifactory in Docker

Sapo runs Artifactory and its PostgreSQL database with Docker Compose. It needs Docker with the Compose plugin.

```bash
# Install and start with the defaults
sapo install --mode docker

# Use another port and directory
sapo install --mode docker --port 8080 --destination ~/my-artifactory

# Keep everything in named Docker volumes
sapo install --mode docker --use-volumes

# Put volumes in empty directories that you choose
sapo install --mode docker --use-volumes --data-path /opt/artifactory/data --etc-path /opt/artifactory/etc --db-path /opt/artifactory/db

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

**Several installations** can run side by side with a different `--destination` and `--port`. You can move the directory of an installation: run `sapo install` for its new place afterwards. Directories that you chose with options such as `--data-path` must stay where they are. Do not copy an installation, because the copy would use the same database.

**Volume sizes**: options such as `--data-size` need a `--volume-driver` that supports them. Docker's default driver does not limit sizes, so sapo rejects them there.

Use the `sapo volume` commands to back up, restore and move volumes.

For Kubernetes, use the [official Helm chart](https://github.com/jfrog/charts/tree/master/stable/artifactory-oss) instead.

## Install Artifactory locally

Without `--mode docker`, sapo downloads Artifactory for your system, verifies its checksum and extracts it. Configuring and starting it is up to you, see [JFrog's documentation](https://jfrog.com/help/r/jfrog-installation-setup-documentation/artifactory-single-node-installation).

```bash
# Install the default version
sapo install

# Install a specific version somewhere else, and keep the archive
sapo install --version 7.111.22 --destination ~/projects/artifactory --keep

# Download the version for another system
sapo install --platform linux
```

The default destination is `~/dev/tools`, or `~\AppData\Local\Programs\Artifactory` for the Windows version. Set `SAPO_INSTALL_DIR` to change it.

## Development

You need [uv](https://docs.astral.sh/uv/) and [just](https://just.systems).

```bash
uv sync
uv run sapo --help

# Everything that the Quality workflow checks: lint, types and tests
just check
```

See [CONTRIBUTING.md](CONTRIBUTING.md) before you open a pull request.

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.
