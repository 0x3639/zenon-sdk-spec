.PHONY: validate test audit-reference reference-vectors

validate:
	python3 tools/znn_spec.py validate

test:
	python3 -m unittest discover -s tests -v

audit-reference:
	@test -n "$(SOURCE)" || (echo "usage: make audit-reference SOURCE=/path/to/znn-typescript-sdk"; exit 2)
	python3 tools/znn_spec.py audit-reference "$(SOURCE)"

reference-vectors:
	@test -n "$(SOURCE)" || (echo "usage: make reference-vectors SOURCE=/path/to/built/znn-typescript-sdk"; exit 2)
	node tools/generate_reference_vectors.mjs "$(SOURCE)" conformance/vectors/reference-generated.json
