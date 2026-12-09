.PHONY: install demo test llm-demo clean

install:
	pip install -e ".[dev]"

demo:
	PYTHONPATH=src python -m miri demo --copy-to examples/runs

test:
	PYTHONPATH=src python -m pytest

llm-demo:
	PYTHONPATH=src MIRI_MODEL=$${MIRI_MODEL:-openai:gpt-4.1-mini} python -m miri demo

clean:
	rm -rf var
