# Sapo user guide

## Contents

1. [Install sapo](#install-sapo)
2. [Choose a mode](#choose-a-mode)
3. [Commands](#commands)
4. [Volumes and backups](#volumes-and-backups)

## Install sapo

You need [uv](https://docs.astral.sh/uv/), which also brings Python when you have no suitable version. Docker mode also needs Docker with the Compose plugin.

```bash
uv tool install git+https://github.com/albertocavalcante/sapo.git
```

[pipx](https://pipx.pypa.io) works too: `pipx install --python python3.13 git+https://github.com/albertocavalcante/sapo.git`.

> [!WARNING]
> Do not install `sapo` from PyPI. That name on PyPI belongs to a different project.

## Choose a mode

| | `--mode local` (default) | `--mode docker` |
|---|---|---|
| What you get | The files of Artifactory, extracted | Artifactory and PostgreSQL, running |
| Where | `~/dev/tools`, or `SAPO_INSTALL_DIR` | `~/.jfrog/artifactory` |
| Next step | Configure and start it yourself | Open http://localhost:8082/ui/ |

The [README](../../README.md#run-artifactory-in-docker) explains Docker mode: where the data is, upgrades and settings.

## Commands

`sapo COMMAND --help` lists every option.

### `sapo install`

```bash
# Download and extract Artifactory
sapo install --version 7.111.22 --destination ~/tools/artifactory

# Run Artifactory in Docker on another port
sapo install --mode docker --port 8083
```

| Option | Mode | Meaning |
|---|---|---|
| `--version` | both | Artifactory version |
| `--destination`, `--dest` | both | Directory to install to |
| `--yes` | both | Do not ask for confirmation |
| `--platform` | local | Download for `darwin`, `linux` or `windows` |
| `--keep` | local | Keep the downloaded archive |
| `--port` | docker | Port on this computer |
| `--no-start` | docker | Only write the files |
| `--use-volumes` | docker | Keep the data in named volumes |

### `sapo releases`

List the versions that you can install, newest first. `--limit 0` lists all of them.

```bash
sapo releases --limit 5
```

### `sapo info`

Show where a version is downloaded from and installed to.

```bash
sapo info --version 7.111.22
```

### `sapo release-notes`

Show where to read the release notes for a version. JFrog requires a login to read them, so sapo prints links instead, and exits with 1.

```bash
sapo release-notes --version 7.111.22
```

## Volumes and backups

```bash
# See the volumes and their names
sapo volume list

# Save a volume to a file, and put it back
sapo volume backup --name artifactory_data_1a2b3c4d --output ~/backups
sapo volume restore --file ~/backups/backup.tar --name artifactory_data_1a2b3c4d
```

`sapo volume --help` lists the other commands, such as `migrate` and `delete`.

Stop Artifactory before you back up or restore. Restoring replaces everything in the volume.
