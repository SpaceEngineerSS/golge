# The survey paper and the research note, rebuilt from the pipeline's outputs.
#
#   make          numbers table, every figure, both PDFs (needs the data)
#   make pdf      both PDFs from the committed numbers and figures (no data)
#   make numbers  numbers.csv, numbers.tex and the generated tables
#   make figures  every figure under figures/
#   make clean    remove build/ and the PDFs
#
# Data: the local data directory (GOLGE_DATA_DIR or the platform default) and
# the archive brought back from TIKE, unpacked at GOLGE_PAPER_TIKE (default:
# golge-paper-data beside the repository); see scripts/paperlib.py.
#
# Tools, pinned: tectonic 0.17.0 (TECTONIC= to point at it) and AASTeX v7.0.2,
# fetched by `make aastex` and checked against its sha256. Python runs in the
# project's environment (uv sync --frozen at the repository root).

PY ?= uv run --no-sync python
TECTONIC ?= tectonic
TECTONIC_VERSION := 0.17.0
AASTEX_URL := https://journals.aas.org/wp-content/uploads/2026/06/aastex702.zip
AASTEX_SHA256 := 008ed27b62a3b1689a256a53893df05080cd01b754b206f4833f864cb16fc25f
BUILD := build
AASTEX := $(BUILD)/aastex702
BST := $(BUILD)/bst/aasjournalv7.1-golge.bst

FIGURE_SCRIPTS := $(wildcard scripts/fig_*.py)
SOURCES_TEX := numbers.tex tab_campaigns.tex tab_prereg.tex refs.bib

.PHONY: all pdf numbers figures aastex tools clean

all: numbers figures pdf

numbers:
	$(PY) scripts/numbers_table.py

figures:
	@for script in $(FIGURE_SCRIPTS); do \
		echo "$$script"; $(PY) $$script || exit 1; \
	done

pdf: golge.pdf rnaas.pdf

golge.pdf: golge.tex $(SOURCES_TEX) $(wildcard figures/*.pdf) | tools aastex $(BST)
	$(TECTONIC) -X compile -Z search-path=$(AASTEX) -Z search-path=$(dir $(BST)) golge.tex

rnaas.pdf: rnaas.tex $(SOURCES_TEX) $(wildcard figures/*.pdf) | tools aastex $(BST)
	$(TECTONIC) -X compile -Z search-path=$(AASTEX) -Z search-path=$(dir $(BST)) rnaas.tex

# AASTeX's bibliography style with one fix (bst-reset.bst explains it), under
# another name; the checked original stays as it was unpacked.
$(BST): $(AASTEX)/aastex702.cls bst-reset.bst
	mkdir -p $(dir $(BST))
	sed -e '/^REVERSE {reverse.pass}$$/{r bst-reset.bst' -e 'd}' $(AASTEX)/aasjournalv7.1.bst > $@
	test "$$(grep -c '^EXECUTE {reset.next.extra}$$' $@)" = 1
	test "$$(grep -c '^REVERSE {reverse.pass}$$' $@)" = 1

tools:
	@$(TECTONIC) --version | grep -q "Tectonic $(TECTONIC_VERSION)" || \
		{ echo "tectonic $(TECTONIC_VERSION) is required (set TECTONIC=)"; exit 1; }

aastex: $(AASTEX)/aastex702.cls

$(AASTEX)/aastex702.cls:
	mkdir -p $(BUILD)
	curl -sSL -o $(BUILD)/aastex702.zip $(AASTEX_URL)
	echo "$(AASTEX_SHA256)  $(BUILD)/aastex702.zip" | sha256sum -c -
	unzip -oq $(BUILD)/aastex702.zip -d $(AASTEX)
	touch $@

clean:
	rm -rf $(BUILD) golge.pdf rnaas.pdf
