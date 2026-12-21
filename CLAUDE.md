# Claude Code Memory

## Repository Information
- **Repository**: https://github.com/albertocavalcante/sapo (public)
- **Main branch**: main
- Changes go through pull requests on GitHub

## Project Commands
- **Package Manager**: uv (use `uv add` not `pip install`)
- **Linting**: `uv run ruff check --fix`
- **Formatting**: `uv run ruff format`
- **Type checking**: `uv run basedpyright` and `uv run ty check`
- **Everything CI runs**: `just check`
- **Lint exceptions**: `per-file-ignores` in `pyproject.toml` lists existing debt; remove entries, never add them
- **Testing**: `uv run pytest`

## Important Notes
- **USE UV NOT PIP**: Always use `uv add` instead of `pip install`
- Never use `git add .` - stage specific files only
- Docker mode is tested with a real Artifactory by the `Docker install` workflow
- `tests/test_docs.py` checks that the `sapo` commands in the documentation exist
