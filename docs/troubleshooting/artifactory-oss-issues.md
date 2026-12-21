# Troubleshooting

The commands with `docker compose` need the directory with the Compose file. That is `docker` in the destination, by default:

```bash
cd ~/.jfrog/artifactory/docker
```

## See what is wrong

```bash
docker compose ps --all
docker compose logs --tail 200 artifactory
docker compose logs --tail 200 postgres
```

The first start takes a few minutes. Until it is finished, the web page may show an error or a loading screen.

## Artifactory does not start

| Message | Cause | What to do |
|---|---|---|
| `port is already allocated` | Something else uses the port | Run `sapo install` again with another `--port` |
| `password authentication failed` | The password in `.env` is not the one of the database | Restore the original `docker/.env` |
| `Permission denied` in `/var/opt/jfrog` | Files in the storage belong to another user | Run `sapo install` again, which checks this |
| `OutOfMemoryError`, or it keeps restarting | Too little memory | Give Docker at least 4 GB, or raise `-Xmx` in `docker/.env` and run `sapo install` again |
| `no space left on device` | The disk of Docker is full | See `docker system df`. Do not prune volumes, they hold your data |

## "The key ... is misplaced or doesnt apply at this location"

Artifactory OSS refuses settings that only Pro knows. This matters when you write a `system.yaml` yourself, for example for a local installation. OSS does not accept these keys:

- `artifactory.primary`, `artifactory.pool`, `artifactory.javaOpts`, `artifactory.network`
- `artifactory.cache`, `artifactory.security`, `artifactory.access`
- `shared.database.properties`

The [example](../examples/oss-minimal-config.yaml) contains the settings that are needed. sapo does not use a `system.yaml` in Docker mode: the settings are in `docker/.env`.

## "Connection reset by peer" on port 8082

The router, which listens on that port, is not running yet. Wait for `docker compose ps` to show `healthy`. If it does not within ten minutes, look for the cause in the logs.

## sapo refuses to install

sapo stops before it changes anything when the request could damage data. The message says why and what to do. The [README](../../README.md#run-artifactory-in-docker) explains the rules.

## Docker forgot the volumes, but the directories are still there

This happens when you chose directories with options such as `--db-path` and Docker was reset or its volumes were pruned. The data is safe, but sapo does not take over directories with files in them. Create the volumes again for the same directories, then repeat your `sapo install` command. For each directory:

```bash
# The ID is SAPO_INSTALL_ID in docker/.env. The types are data, logs, etc, backup and postgresql.
docker volume create artifactory_postgresql_ID \
  --opt type=none --opt o=bind --opt device=/opt/artifactory/db
```

## Get help

Open an [issue](https://github.com/albertocavalcante/sapo/issues) with the sapo command, its output and the logs. **Remove passwords first**: do not attach `docker/.env`.
