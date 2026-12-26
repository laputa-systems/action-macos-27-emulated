SHELL := /bin/sh
PYTHON ?= python3
EVAL := $(PYTHON) tools/eval/run.py
CASES ?=
TARGET ?= candidate
LAUNCHER ?=
RESULTS ?=
CANDIDATE_SHA ?=
UPDATE ?=
FORCE ?=
REQUIRE_HOST_DRIVERS ?=

.PHONY: help status next manifest baseline check ratchet preflight oracle

help:
	@printf '%s\n' \
	  'make status                         show approved phases, queue, claims and baseline' \
	  'make next                           print the next ready unit or the owner checkpoint' \
	  'make manifest                       regenerate the fixtures manifest' \
	  'make oracle                         re-record oracle receipts on the macOS oracle host' \
	  'make baseline                       generate the initial baseline on the macOS oracle host' \
	  'make check CASES=ID[,ID] [TARGET=oracle] [LAUNCHER=path] [RESULTS=path] [CANDIDATE_SHA=sha]' \
	  'make ratchet RESULTS=path [UPDATE=1]' \
	  'make preflight [REQUIRE_HOST_DRIVERS=1]'

status:
	@$(EVAL) status

next:
	@$(EVAL) next

manifest:
	@$(EVAL) manifest

oracle:
	@$(EVAL) oracle $(if $(FORCE),--force,)

baseline:
	@$(EVAL) baseline $(if $(FORCE),--force,)

check:
	@$(EVAL) check --target $(TARGET) --cases '$(CASES)' --launcher '$(LAUNCHER)' \
	  --out '$(if $(RESULTS),$(RESULTS),.work/results.json)' \
	  $(if $(CANDIDATE_SHA),--candidate-sha '$(CANDIDATE_SHA)',)

ratchet:
	@$(EVAL) ratchet --results '$(if $(RESULTS),$(RESULTS),.work/results.json)' $(if $(UPDATE),--update,)

preflight:
	@$(EVAL) preflight $(if $(REQUIRE_HOST_DRIVERS),--require-host-drivers,) $(if $(SKIP_NEGATIVE_CONTROLS),--skip-negative-controls,)
