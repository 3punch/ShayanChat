.PHONY: run test lint docker-build

run:
	python bot.py

test:
	python -m pytest

lint:
	ruff check src tests bot.py

docker-build:
	docker build -t shayanchat .
