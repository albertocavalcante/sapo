# List recipes
default:
    @just --list

# Install the project and its development tools
setup:
    poetry install

# Apply formatting and safe lint fixes
fix:
    poetry run ruff check --fix .
    poetry run ruff format .

# Lint and check formatting
lint:
    poetry run ruff check .
    poetry run ruff format --check .

# Run both type checkers
types:
    poetry run basedpyright
    poetry run ty check

# Run the tests
test *args:
    poetry run pytest {{ args }}

# Everything CI runs
check: lint types test
