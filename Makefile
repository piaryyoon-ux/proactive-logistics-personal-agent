.PHONY: install demo test llm-demo pdf clean

install:
	pip install -e ".[dev]"

demo:
	PYTHONPATH=src python -m miri demo --copy-to examples/runs

test:
	PYTHONPATH=src python -m pytest

llm-demo:
	PYTHONPATH=src MIRI_MODEL=$${MIRI_MODEL:-openai:gpt-4.1-mini} python -m miri demo

pdf:
	COVER=1 LEADF=1.82 MX=26 MT=21 MB=19 python3 tools/build_proposal_pdf.py docs/PROPOSAL_10P.md docs/PROPOSAL_10P.pdf 13.2

clean:
	rm -rf var
