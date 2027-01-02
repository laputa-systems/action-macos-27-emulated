SHELL := /bin/sh
PYTHON ?= python3
EVAL := $(PYTHON) tools/eval/run.py
CASES ?=
TARGET ?= candidate
LAUNCHER ?=
RESULTS ?=
CANDIDATE_SHA ?=
SUITE ?= runtime
PHASE ?= F2
UPDATE ?=
FORCE ?=
REQUIRE_HOST_DRIVERS ?=

.PHONY: help status next info manifest baseline check ratchet gate preflight oracle

help:
	@printf '%s\n' \
	  'make status                         show approved phases, typed ticket queue states, reservations and baseline' \
	  'make next                           print the next ready unit from work/tickets; exits 2 at a STOP (checkpoint or open claim)' \
	  'make info                           print epoch, corpus, oracle, fixture and evaluator digests' \
	  'make manifest                       regenerate the fixtures manifest' \
	  'make oracle                         re-record oracle receipts on the macOS oracle host' \
	  'make baseline [FORCE=1] [PRESERVE_ACCEPTED=1]  generate the baseline on the macOS oracle host; PRESERVE_ACCEPTED keeps the accepted roster' \
	  'make check CASES=ID[,ID|glob] [SUITE=runtime|host|cross|all] [TARGET=oracle] [LAUNCHER=path] [RESULTS=path] [CANDIDATE_SHA=sha]' \
	  'make ratchet [RESULTS=path | LAUNCHER=path CANDIDATE_SHA=sha SUITE=... CASES=...] [UPDATE=1]' \
	  'make gate PHASE=F2 RESULTS=path [CANDIDATE_SHA=sha]   fail unless baseline + phase closing set all pass' \
	  'make preflight [REQUIRE_HOST_DRIVERS=1]'

status:
	@$(EVAL) status

next:
	@$(EVAL) next

info:
	@$(EVAL) info

manifest:
	@$(EVAL) manifest

oracle:
	@$(EVAL) oracle $(if $(FORCE),--force,) $(if $(CASES),--cases '$(CASES)',)

baseline:
	@$(EVAL) baseline $(if $(FORCE),--force,) $(if $(PRESERVE_ACCEPTED),--preserve-accepted,)

check:
	@$(EVAL) check --target $(TARGET) --suite $(SUITE) --cases '$(CASES)' --launcher '$(LAUNCHER)' \
	  --out '$(if $(RESULTS),$(RESULTS),.work/results.json)' \
	  $(if $(CANDIDATE_SHA),--candidate-sha '$(CANDIDATE_SHA)',)

ratchet:
	@$(EVAL) ratchet --results '$(if $(RESULTS),$(RESULTS),.work/results.json)' --suite $(SUITE) --cases '$(CASES)' \
	  $(if $(LAUNCHER),--launcher '$(LAUNCHER)',) $(if $(CANDIDATE_SHA),--candidate-sha '$(CANDIDATE_SHA)',) $(if $(UPDATE),--update,)

gate:
	@$(EVAL) gate --phase '$(PHASE)' --results '$(if $(RESULTS),$(RESULTS),.work/results.json)' \
	  $(if $(CANDIDATE_SHA),--candidate-sha '$(CANDIDATE_SHA)',)

preflight:
	@$(EVAL) preflight $(if $(REQUIRE_HOST_DRIVERS),--require-host-drivers,) $(if $(SKIP_NEGATIVE_CONTROLS),--skip-negative-controls,)
