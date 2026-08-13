.DEFAULT_GOAL := prepare

.PHONY: help
help: ## Show available make targets.
	@echo "Available make targets:"
	@awk 'BEGIN { FS = ":.*## " } /^[A-Za-z0-9_.-]+:.*## / { printf "  %-20s %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

.PHONY: install-prek
install-prek: ## Install prek and repo git hooks.
	@echo "==> Installing prek"
	@uv tool install prek
	@echo "==> Installing git hooks with prek"
	@uv tool run prek install

.PHONY: prepare
prepare: download-deps install-prek ## Sync dependencies for all workspace packages and install prek hooks.
	@echo "==> Syncing dependencies for all workspace packages"
	@uv sync --frozen --all-extras --all-packages

.PHONY: prepare-build
prepare-build: download-deps ## Sync dependencies for releases without workspace sources.
	@echo "==> Syncing dependencies for release builds (no sources)"
	@uv sync --all-extras --all-packages --no-sources

.PHONY: format format-ustc-code format-kosong format-pykaos
format: format-ustc-code format-kosong format-pykaos ## Auto-format all workspace packages.
format-ustc-code: ## Auto-format USTC Code sources with ruff.
	@echo "==> Formatting USTC Code sources"
	@uv run ruff check --fix
	@uv run ruff format
format-kosong: ## Auto-format kosong sources with ruff.
	@echo "==> Formatting kosong sources"
	@uv run --project packages/kosong --directory packages/kosong ruff check --fix
	@uv run --project packages/kosong --directory packages/kosong ruff format
format-pykaos: ## Auto-format pykaos sources with ruff.
	@echo "==> Formatting pykaos sources"
	@uv run --project packages/kaos --directory packages/kaos ruff check --fix
	@uv run --project packages/kaos --directory packages/kaos ruff format
.PHONY: check check-ustc-code check-kosong check-pykaos
check: check-ustc-code check-kosong check-pykaos ## Run linting and type checks for all packages.
check-ustc-code: ## Run linting and type checks for USTC Code.
	@echo "==> Checking USTC Code (ruff + pyright + ty; ty is non-blocking)"
	@uv run ruff check
	@uv run ruff format --check
	@uv run pyright
	@uv run ty check || true
check-kosong: ## Run linting and type checks for kosong.
	@echo "==> Checking kosong (ruff + pyright + ty; ty is non-blocking)"
	@uv run --project packages/kosong --directory packages/kosong ruff check
	@uv run --project packages/kosong --directory packages/kosong ruff format --check
	@uv run --project packages/kosong --directory packages/kosong pyright
	@uv run --project packages/kosong --directory packages/kosong ty check || true
check-pykaos: ## Run linting and type checks for pykaos.
	@echo "==> Checking pykaos (ruff + pyright + ty; ty is non-blocking)"
	@uv run --project packages/kaos --directory packages/kaos ruff check
	@uv run --project packages/kaos --directory packages/kaos ruff format --check
	@uv run --project packages/kaos --directory packages/kaos pyright
	@uv run --project packages/kaos --directory packages/kaos ty check || true
.PHONY: test test-ustc-code test-kosong test-pykaos
test: test-ustc-code test-kosong test-pykaos ## Run all test suites.
test-ustc-code: ## Run USTC Code tests.
	@echo "==> Running USTC Code tests"
	@uv run pytest tests -vv
	@uv run pytest tests_e2e -vv
test-kosong: ## Run kosong tests (including doctests).
	@echo "==> Running kosong tests"
	@uv run --project packages/kosong --directory packages/kosong pytest --doctest-modules -vv
test-pykaos: ## Run pykaos tests.
	@echo "==> Running pykaos tests"
	@uv run --project packages/kaos --directory packages/kaos pytest tests -vv
.PHONY: build build-ustc-code build-kosong build-pykaos build-bin build-bin-onedir
build: build-ustc-code build-kosong build-pykaos ## Build Python packages for release.
build-ustc-code: ## Build the ustc-code sdist and wheel.
	@echo "==> Building ustc-code distributions"
	@uv build --package ustc-code --no-sources --out-dir dist
build-kosong: ## Build the kosong sdist and wheel.
	@echo "==> Building kosong distributions"
	@uv build --package kosong --no-sources --out-dir dist/kosong
build-pykaos: ## Build the pykaos sdist and wheel.
	@echo "==> Building pykaos distributions"
	@uv build --package pykaos --no-sources --out-dir dist/pykaos
build-bin: ## Build the standalone executable with PyInstaller (one-file mode).
	@echo "==> Building PyInstaller binary (one-file)"
	@uv run pyinstaller ustc-code.spec
	@mkdir -p dist/onefile
	@if [ -f dist/ustc-code.exe ]; then mv dist/ustc-code.exe dist/onefile/; elif [ -f dist/ustc-code ]; then mv dist/ustc-code dist/onefile/; fi
build-bin-onedir: ## Build the standalone executable with PyInstaller (one-dir mode).
	@echo "==> Building PyInstaller binary (one-dir)"
	@rm -rf dist/onedir dist/ustc-code
	@uv run pyinstaller ustc-code.spec
	@if [ -f dist/ustc-code/ustc-code-exe.exe ]; then mv dist/ustc-code/ustc-code-exe.exe dist/ustc-code/ustc-code.exe; elif [ -f dist/ustc-code/ustc-code-exe ]; then mv dist/ustc-code/ustc-code-exe dist/ustc-code/ustc-code; fi
	@mkdir -p dist/onedir && mv dist/ustc-code dist/onedir/
.PHONY: ai-test
ai-test: ## Run the test suite with USTC Code.
	@echo "==> Running AI test suite"
	@uv run tests_ai/scripts/run.py tests_ai

.PHONY: gen-changelog gen-docs
gen-changelog: ## Generate changelog with USTC Code.
	@echo "==> Generating changelog"
	@uv run ustc-code --yolo --prompt /skill:gen-changelog
gen-docs: ## Generate user docs with USTC Code.
	@echo "==> Generating user docs"
	@uv run ustc-code --yolo --prompt /skill:gen-docs

include ustc_code/deps/Makefile
