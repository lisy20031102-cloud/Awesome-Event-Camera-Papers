.DEFAULT_GOAL := check

PYTHON ?= python

.PHONY: install format lint test validate render-check check

install:
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -e ".[dev]"

format:
	$(PYTHON) -m ruff format src tests

lint:
	$(PYTHON) -m ruff check src tests
	$(PYTHON) -m ruff format --check src tests
	$(PYTHON) -m mypy src

test:
	$(PYTHON) -m pytest --cov=event_camera_papers --cov-report=term-missing

validate:
	$(PYTHON) -m event_camera_papers.cli validate

render-check:
	$(PYTHON) -m event_camera_papers.cli render
	git diff --exit-code -- README.md README.zh-CN.md

check: lint test validate render-check
