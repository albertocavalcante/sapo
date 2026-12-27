# Contributing

You need [uv](https://docs.astral.sh/uv/) and [just](https://just.systems).

```bash
uv sync
just check   # everything that the Quality workflow checks: lint, types and tests
```

- Add dependencies with `uv add`, not `pip`.
- Keep the code portable to Linux, macOS and Windows, and type-annotated.
- `per-file-ignores` in `pyproject.toml` lists existing lint debt. Remove
  entries, do not add them.
- `tests/test_docs.py` checks that the `sapo` commands in the documentation
  exist.
- The `Docker install` workflow tests Docker mode with a real Artifactory.
- The `Quality` workflow also requires 90% test coverage.
- Pin GitHub Actions to a full commit SHA.
- Changes go through pull requests.
