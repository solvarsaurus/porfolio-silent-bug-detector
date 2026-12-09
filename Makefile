# Run inside the project venv.
.PHONY: check
check:
	ruff check .
	ruff format --check .
	pyright
	pytest -q
