.PHONY: run test lint docker-build check

run:
	python bot.py

check:
	python scripts/check_setup.py

test:
	python -m pytest

lint:
	ruff check src tests bot.py

docker-build:
	docker build -t shayanchat .
