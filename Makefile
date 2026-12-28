.PHONY: check

check:
	@plan=$$(tr -d '\r' < docs/agents/checks.md | awk -F'|' 'NF >= 8 { if (!seen++) next; for (i = 2; i <= 8; i++) gsub(/^[ \t`]+|[ \t`]+$$/, "", $$i); if ($$2 ~ /^[-:]+$$/) next; if ($$8 !~ /^(filled$$|skipped \((state|user)\):)/) print "empty", $$2; else if ($$7 == "yes" && $$8 == "filled" && $$4 != "-" && $$4 != "") print "run", $$4; else print "off", $$2 }'); \
	if [ -z "$$plan" ]; then echo "check: docs/agents/checks.md holds no row of the check table"; exit 1; fi; \
	undecided=$$(printf '%s\n' "$$plan" | awk '$$1 == "empty" { printf "%s ", $$2 }'); \
	if [ -n "$$undecided" ]; then \
	  files=$$(git ls-files --cached --others --exclude-standard) || files=unreadable; \
	  if printf '%s\n' "$$files" | grep -v -E '\.md$$|^LICENSE[^/]*$$|^\.gitignore$$|^\.gitattributes$$|^\.editorconfig$$|^\.claude/|^\.github/workflows/checks\.yml$$|^(GNUm|[Mm])akefile$$' | grep -q .; then \
	    echo "check: this project holds code, and these check classes are not decided yet: $$undecided"; \
	    echo "check: run /devloop:setup-checks on this branch, which decides them"; \
	    exit 1; \
	  fi; \
	  echo "check: nothing to check yet, this project holds no code"; \
	  exit 0; \
	fi; \
	red=; \
	for target in $$(printf '%s\n' "$$plan" | awk '$$1 == "run" { print $$2 }'); do \
	  $(MAKE) "$$target" || red="$$red $$target"; \
	done; \
	if [ -n "$$red" ]; then echo "check: red:$$red"; exit 1; fi

.PHONY: test-one

test-one:
	@test -n "$(NAME)" || { echo "test-one: give NAME=<test name>"; exit 1; }
	uv run pytest -x -k "$(NAME)"

.PHONY: fmt-write

fmt-write:
	uv run ruff format .
	node_modules/.bin/biome format --write

.PHONY: services-up

services-up:
	@echo "services-up: no service has to run"

.PHONY: fmt fmt-file lint lint-file types test-file test-unit test-integration test-e2e scan-secrets scan-deps scan-code

fmt:
	uv run ruff format --check .
	node_modules/.bin/biome format

fmt-file:
	@test -n "$(FILE)" || { echo "fmt-file: give FILE=<path>"; exit 1; }
	@case "$(FILE)" in *.py) uv run ruff format --check "$(FILE)" ;; *) node_modules/.bin/biome format "$(FILE)" ;; esac

lint:
	uv run ruff check .
	node_modules/.bin/biome lint

lint-file:
	@test -n "$(FILE)" || { echo "lint-file: give FILE=<path>"; exit 1; }
	@case "$(FILE)" in *.py) uv run ruff check "$(FILE)" ;; *) node_modules/.bin/biome lint "$(FILE)" ;; esac

types:
	uv run mypy

test-file:
	@test -n "$(FILE)" || { echo "test-file: give FILE=<path>"; exit 1; }
	uv run pytest -x "$(FILE)"

test-unit:
	uv run pytest tests/test_household.py

test-integration:
	uv run pytest tests/test_bridge.py tests/test_web.py tests/test_helper_mac.py

test-e2e:
	uv run pytest -x tests/test_page.py

scan-secrets:
	gitleaks git --no-banner

scan-deps:
	osv-scanner scan source -r .

scan-code:
	uv run semgrep scan --config p/python --config p/javascript --metrics=off --error haushalt
