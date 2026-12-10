# obs-director - common tasks. Requires Python >= 3.11 and FFmpeg on PATH.
VENV ?= .venv
PY   := $(VENV)/bin/python

.PHONY: install test selftest mock clean

$(VENV):
	python3 -m venv $(VENV)

install: $(VENV)        ## create .venv and install obs-director (editable) + test deps
	$(PY) -m pip install -q --upgrade pip
	$(PY) -m pip install -q -e ".[test,ocr]"
	@echo "activate with: source $(VENV)/bin/activate"

test: install           ## unit + integration tests (uses the mock OBS)
	$(PY) -m pytest -q tests

selftest: install       ## CLI end-to-end run against the mock OBS
	PATH=$(CURDIR)/$(VENV)/bin:$$PATH scripts/selftest.sh

mock: install           ## run a mock OBS on ws://127.0.0.1:4455 (password: mock)
	$(VENV)/bin/obs-director mock --password mock

clean:
	rm -rf $(VENV) sessions mock-recordings *.egg-info .pytest_cache
