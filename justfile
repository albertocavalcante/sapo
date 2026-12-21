# List recipes
default:
    @just --list

# Install the project and its development tools
setup:
    uv sync

# Apply formatting and safe lint fixes
fix:
    uv run ruff check --fix .
    uv run ruff format .

# Lint and check formatting
lint:
    uv run ruff check .
    uv run ruff format --check .

# Run both type checkers
types:
    uv run basedpyright
    uv run ty check

# Run the tests
test *args:
    uv run pytest {{ args }}

# Everything CI runs
check: lint types test
