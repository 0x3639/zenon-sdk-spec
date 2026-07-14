.PHONY: validate test audit-reference

validate:
	python3 tools/znn_spec.py validate

test:
	python3 -m unittest discover -s tests -v

audit-reference:
	@test -n "$(SOURCE)" || (echo "usage: make audit-reference SOURCE=/path/to/znn-typescript-sdk"; exit 2)
	python3 tools/znn_spec.py audit-reference "$(SOURCE)"
