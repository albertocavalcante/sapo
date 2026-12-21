# Claude Code Memory

## Repository Information
- **Repository**: https://github.com/albertocavalcante/sapo (public)
- **Main branch**: main
- Changes go through pull requests on GitHub

## Project Commands
- **Package Manager**: Poetry (use `poetry add` not `pip install`)
- **Linting**: `poetry run ruff check --fix`
- **Formatting**: `poetry run ruff format`
- **Type checking**: `poetry run basedpyright` and `poetry run ty check`
- **Everything CI runs**: `just check`
- **Lint exceptions**: `per-file-ignores` in `pyproject.toml` lists existing debt; remove entries, never add them
- **Testing**: `poetry run pytest`

## Important Notes
- **USE POETRY NOT PIP**: Always use `poetry add` instead of `pip install`
- Never use `git add .` - stage specific files only
- Docker mode is tested with a real Artifactory by the `Docker install` workflow
- `tests/test_docs.py` checks that the `sapo` commands in the documentation exist
