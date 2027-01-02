# XSH workload revision advance — `df05e890` → `c7b6006068c183d49c1b57be0e878270c2543d17` (c7b600606)

Owner steering (via Chief of Staff, 2027-01-02; lane xsh781-corpus-revision): incorporate
XSH-781 (`xshi` re-enters the prompt after SIGTERM/SIGHUP) and XSH-782 (`wait_children` drops
terminal cancellation when a cancelled stage finishes) into the frozen emulation corpus through
the normal revision qualification procedure. Preserve the historical evidence, but stop
spending qualification cycles on obsolete behavior.

This lane does the corpus re-pin (source archive, per-case manifests, suite ledgers, release
fixture, nested allowlist for the new Hypervisor.framework import, oracle receipts, baseline).
The runtime promotion and the both-runner qualification gate are the captain's; the runtime
pin, fork pins and the candidate are not touched here. The `df05e890` receipts are archived
unedited under `campaign/cases/oracle/archive/df05e890/`; no further qualification cycles run
on `df05e890`.

## Revision

| | old | new |
|---|---|---|
| `workload-xsh` | `laputa-systems/xsh@df05e890cc1d518343944e3108c311a11b852ac7` | `laputa-systems/xsh@c7b6006068c183d49c1b57be0e878270c2543d17` |
| XSH master head | `df05e890cc1d518343944e3108c311a11b852ac7` (first `origin/master` commit containing PR #1815) | `c7b6006068c183d49c1b57be0e878270c2543d17` (first `origin/master` commit containing both XSH-781 and XSH-782; merge of PR #1933 `fix/xsh-782-wait-children-order`) |
| source archive `campaign/cases/fixtures/buildxsh/xsh-src.tar.gz` | 23,730,669 B sha256 `8786d24b3b0d3221812372c4093e9c28d6e6aa33ef24c9bb3b2a24b26ecea89a` | 24,142,661 B sha256 `43a97c37c7e0c49b2642a789bdf7c8f6d4c87e14df5ad869688a38279cc40fca` |
| archive generation | `git -C ~/repos/laputa-systems/xsh archive --format=tar df05e890cc1d518343944e3108c311a11b852ac7 \| gzip -n` | `git -C ~/repos/laputa-systems/xsh archive --format=tar c7b6006068c183d49c1b57be0e878270c2543d17 \| gzip -n` |

Verification (`~/repos/laputa-systems/xsh`, all exit 0):

```sh
git merge-base --is-ancestor a600c573c74a134d2d4e1c9e282a657e854dd5a0 c7b6006068c183d49c1b57be0e878270c2543d17
git merge-base --is-ancestor 9b84e403427bc8863eda254e06049bdc9a3ceeec c7b6006068c183d49c1b57be0e878270c2543d17
```

- XSH-781 fix `a600c573c` (`fix(xshi): stop re-entering prompt after a termination signal`;
  PR #1928 from `fix/xsh-781-sigterm-prompt`, merged as `941d713b5` on 2027-01-01 10:04:29 -0500)
  is in `c7b600606` via its first-parent history (`941d713b5` is an ancestor; `6821ebcb1`, the
  preceding first-parent commit, exits 1, i.e. the fix arrived with `941d713b5`).
- XSH-782 fix `9b84e4034` (`fix(process): check cancellation after the last stage finishes`;
  PR #1933 from `fix/xsh-782-wait-children-order`, merged as `c7b600606` on 2027-01-01 11:09:43 -0500)
  is in `c7b600606`; `941d713b5` (the XSH-781-only commit) does NOT contain it
  (`git merge-base --is-ancestor 9b84e4034 941d713b5` exits 1), so the pin moved past it.
- `c7b600606` is the first `origin/master` commit that contains both fixes (first-parent scan
  `git rev-list --first-parent --reverse 941d713b5..origin/master`); the complete release tag
  `release-07c42cdadc5a6ecb4aacf157fa3355d5ab8137fb` (on origin, 2027-01-01 17:35:52 -0500) contains
  both as well but is 97 first-parent merges / 696 commits ahead of `df05e890` versus 81 / 592 for
  `c7b600606`. The first-origin/master-commit choice matches the previous revision advance.
- Delta: `git rev-list --count df05e890cc1d518343944e3108c311a11b852ac7..c7b6006068c183d49c1b57be0e878270c2543d17` = 592 commits
  (81 first-parent merges), 393 changed paths. Includes the XSH-781 prompt re-entry fix
  (`crates/xshi/src/interactive/term.rs`, `repl.rs`), the XSH-782 termination cancellation fix
  (`src/runtime/process.rs`), the XSH-779 duplex poll fix (`tests/xsh/process-duplex.xsh`), the
  darwin.hv Hypervisor.framework module (`src/modules/darwin*`), crypto SAE/AES-KW/HMAC/PBKDF2,
  zip/search/fuzzy/source_count stdlib modules, `native_executable_cache`, native profile phases,
  and the cgroup/process/unix/sema changes.
- LICENSE at the new revision is byte-identical (`5f4c342289f94a4d110aadbf35f3ca4a49c76ce92301c8524078499e31bd722c`, MIT).
  New bundled vendored crate `crates/vendor/aes-kw` (aes-kw 0.3.1, `MIT OR Apache-2.0`,
  `LICENSE-MIT` and `LICENSE-APACHE` present; vendored because the dependency mirror lacks
  aes-kw 0.3.1). Provenance: `campaign/provenance/repin-delta-xsh-781.md`.

## Oracle epoch and host re-pin

The oracle epoch name stays `darwin27.3.1-26C91` and the identity digest stays
`bf30fcadfbdc1b03c9451f98df2a0b652967c956d7f083a6ad137fbff31366c4`: the native oracle host was
re-pinned from the unreachable `oracle` alias to `sentry` (same macOS 27.3.1 build 26C91, whose
identity document `probes/oracle/identity.json` already records `hostname: sentry` — the epoch
was recorded on this host in `4a59606`). The owner answer and the re-pin record, including
`python3 probes/oracle/identity.py --verify probes/oracle/identity.json` ->
`{"ok": true, "oracle_epoch": "darwin27.3.1-26C91"}` on sentry, are in
`campaign/preflight/oracle-epoch-repin-sentry.md`. All receipts below were recorded on `sentry`
under `cmd_oracle`'s identity verification, with cargo jobs capped and oracle runs serialized.

The two changes (revision and host re-pin) are distinguishable: every `xsh.suite.*` receipt in
the comparison below is old revision `df05e890` @ epoch `darwin27.3.1-26C91` (recorded 2026-12-29,
archived) versus new revision `c7b600606` @ the same epoch (recorded 2027-01-02 on `sentry`).
Non-XSH receipts are untouched by this lane: the baseline regeneration re-recorded them and
their bytes and `oracle_identity_sha256` are unchanged.

## Commands run

```sh
git -C ~/repos/laputa-systems/xsh fetch origin refs/heads/master:refs/remotes/origin/master
git -C ~/repos/laputa-systems/xsh merge-base --is-ancestor a600c573c74a134d2d4e1c9e282a657e854dd5a0 c7b6006068c183d49c1b57be0e878270c2543d17
git -C ~/repos/laputa-systems/xsh merge-base --is-ancestor 9b84e403427bc8863eda254e06049bdc9a3ceeec c7b6006068c183d49c1b57be0e878270c2543d17
git -C ~/repos/laputa-systems/xsh archive --format=tar c7b6006068c183d49c1b57be0e878270c2543d17 | gzip -n > campaign/cases/fixtures/buildxsh/xsh-src.tar.gz
shasum -a 256 campaign/cases/fixtures/buildxsh/xsh-src.tar.gz
# native macOS verification-profile build + listing at /private/tmp/xsh-oracle/src (short canonical path)
CARGO_BUILD_JOBS=6 sh qualification/xsh/scripts/oracle_run.sh <case_id> <outdir>   # builds the pinned archive
python3 qualification/xsh/scripts/collect_manifests.py --source /private/tmp/xsh-oracle/src \
    --artifacts /private/tmp/xsh-oracle/artifacts.jsonl --xsht /private/tmp/xsh-oracle/src/target/verification/xsht \
    --out qualification/xsh/manifests
python3 tools/eval/run.py oracle --force --cases 'xsh.suite.*'
# release fixture: strict dist build in the Linux arm64 container xsh781-rel, exact R_new tree
docker --context ctrs exec xsh781-rel sh -c 'cd /tmp/xsh-rel && sh /tmp/xsh-rel/build-release.sh /tmp/xsh-rel/src /tmp/xsh-rel/relink'
python3 toolchain/relink/gen-stubs.py      # new Hypervisor.framework allowlist/stub; gen-stubs.py --check ok
python3 release/payload-from-dist.py --dist-dir /tmp/xsh-rel/src/target/aarch64-apple-darwin/dist \
    --closure-check /tmp/xsh-rel/relink/check-closure.py --symbols-dir /tmp/xsh-rel/relink/symbols
python3 release/package-release.py package --root /tmp/xsh-rel/src --tag release-c7b6006068c183d49c1b57be0e878270c2543d17
python3 release/package-release.py validate --root /tmp/xsh-rel/src --tag release-c7b6006068c183d49c1b57be0e878270c2543d17 --targets aarch64-apple-darwin
python3 release/package-release.py core --root /tmp/xsh-rel/src --tag release-c7b6006068c183d49c1b57be0e878270c2543d17
python3 release/package-release.py archive --root /tmp/xsh-rel/src --tag release-c7b6006068c183d49c1b57be0e878270c2543d17 --targets aarch64-apple-darwin
python3 release/verify-artifacts.py /tmp/xsh-rel/src/dist --tag release-c7b6006068c183d49c1b57be0e878270c2543d17 --core-root /tmp/xsh-rel/src
python3 qualification/release/run-case.py --case xsh.release.native_hardware.v1 --target oracle --out <tmp> \
    --artifact campaign/cases/fixtures/release/xsh-release-c7b6006068c183d49c1b57be0e878270c2543d17-aarch64-apple-darwin \
    --receipt campaign/cases/oracle/xsh.release.native_hardware.v1.release-receipt.json --work-dir .work/tmp/release-oracle
python3 tools/eval/run.py oracle --force --cases 'xsh.release.*'
CARGO_BUILD_JOBS=6 python3 tools/eval/run.py oracle --force --cases 'build.xsh_release.v1'
make manifest
python3 tools/eval/run.py baseline --force --preserve-accepted
python3 tools/eval/run.py preflight
```

`make manifest` also refreshed the `fixtures-manifest.tsv` entries for the new
`buildxsh/xsh-src.tar.gz` (24,142,661 B `43a97c37…`), `buildxsh/build.sh` (new expected digest) and
the new `release/xsh-release-c7b600606…-aarch64-apple-darwin` fixture (24,557,344 B sha256
`27caad7c…`) and its `.sha256` sidecar; `release/SHA256SUMS` now lists the
`xsh-release-c7b600606…-aarch64-apple-darwin.tar.xz` (sha256 `c66b3388…`).
`campaign/cases/cross.tsv` `build.xsh_release.v1` `source_manifest_sha256` is the recomputed
`tree_digest("campaign/cases/fixtures/buildxsh")` = `ee79b12a2951d252011c8dfc90e78783a67e3b77a14dd2fd96d66bbddba2d3aa`.

## Manifest deltas (per-case test-ID sets, old manifest -> new manifest)

24 per-case manifests under `qualification/xsh/manifests/` (and the same bytes in
`campaign/cases/suites/`), re-frozen from the native macOS verification-profile build of the
new archive with `collect_manifests.py` on sentry. Total test IDs: **13270 -> 13414**
(+144). **6** of 24 cases changed their ID set; 18 are unchanged (same selector, same tests).
Every manifest's `source.commit`/`source.archive_sha256` changed, so every manifest file digest
changed; the `test_ids_sha256` changed only in the 6 cases below.

| case | old IDs | new IDs | delta | manifest sha256 (new) |
|---|---|---|---|---|
| `xsh.suite.crate.graviola-cpu.v1` | 2 | 2 | unchanged | `c541cddb392589d3…` |
| `xsh.suite.crate.oxish-client.v1` | 129 | 129 | unchanged | `7884af84c1c1c56d…` |
| `xsh.suite.crate.xsh-allocator.v1` | 46 | 46 | unchanged | `ccfc548229b0894f…` |
| `xsh.suite.crate.xsh-archive.v1` | 118 | 118 | unchanged | `2f89acb9cb0ceddf…` |
| `xsh.suite.crate.xsh-fs.v1` | 61 | 61 | unchanged | `813ca3dc5547c739…` |
| `xsh.suite.crate.xsh-fuzz.v1` | 37 | 37 | unchanged | `84e6582b53532478…` |
| `xsh.suite.crate.xsh-net.v1` | 78 | 78 | unchanged | `472e5a28ac0cdc9f…` |
| `xsh.suite.crate.xsh-registry.v1` | 29 | 29 | unchanged | `c13a988411c84041…` |
| `xsh.suite.crate.xsh-root.v1` | 31 | 31 | unchanged | `ca3bab97b6907e07…` |
| `xsh.suite.crate.xsh.v1` | 3795 | 3858 | +63 / −0 | `a5dde705e37b8c4d…` |
| `xsh.suite.crate.xshi.v1` | 360 | 360 | unchanged | `94774ac1b773ea89…` |
| `xsh.suite.crate.xsht.v1` | 656 | 663 | +7 / −0 | `3a9e614025a3f382…` |
| `xsh.suite.rust.ambient_fs_policy.v1` | 2 | 2 | unchanged | `879f9a59a0e3d7ab…` |
| `xsh.suite.rust.core_compat_boundaries.v1` | 14 | 14 | unchanged | `ae893a9294c4c364…` |
| `xsh.suite.rust.core_compat_extra.v1` | 44 | 44 | unchanged | `f6df7fe26d7de583…` |
| `xsh.suite.rust.fs_transfer.v1` | 85 | 85 | unchanged | `8af9193914c814b0…` |
| `xsh.suite.rust.integration.v1` | 360 | 366 | +6 / −0 | `2540e9e12bf4b066…` |
| `xsh.suite.rust.linux_priv.v1` | 0 | 0 | unchanged | `103b800dfc84eaac…` |
| `xsh.suite.rust.symbol_plateau.v1` | 1 | 1 | unchanged | `f2927a6ccd8e41c9…` |
| `xsh.suite.rust.xshi_cli.v1` | 16 | 17 | +1 / −0 | `5eec276f4593a251…` |
| `xsh.suite.rust.xshi_parity.v1` | 377 | 377 | unchanged | `649b97eda89588c8…` |
| `xsh.suite.scripts.spec.v1` | 79 | 79 | unchanged | `8b3d990e1790b47a…` |
| `xsh.suite.scripts.stdlib.v1` | 1659 | 1708 | +49 / −0 | `e6fb37ac582a8ee8…` |
| `xsh.suite.scripts.top.v1` | 5291 | 5309 | +19 / −1 | `0b0998c6ce800240…` |

`xsh.suite.rust.xshi_cli.v1` gains the XSH-781 regression test
`xshi_cli::terminal_storm::termination_signal_does_not_reprint_the_prompt_after_cleanup`
(`crates/xshi/tests/terminal_storm/mod.rs`; PTY test, SIGTERM and SIGHUP). `xsh.suite.crate.xsh.v1`
gains the XSH-782 unit test
`xsh::runtime::process::tests::wait_children_observes_a_cancellation_recorded_as_the_last_stage_finishes`.
`xsh.suite.scripts.top.v1` gains the XSH-779 duplex poll test
`tests/xsh/process-duplex.xsh::test_duplex_echo_round_trips_do_not_pay_a_poll_sleep` and renames
`tests/xsh/profile-compare.xsh::test_profile_compare_matches_a_qualified_sampling_site_by_location`
to two tests. No test ID is removed except that rename.

### `xsh.suite.crate.xsh.v1`

Manifest sha256 `a5dde705e37b8c4d91233f27526e72052bd2f9ea2a45e66ad020ed139ad08638` (old `509426ce847d48c266b77f03f86f821782a4042d0f621615ecff0302c3286802`).

Added (63):

- `xsh::loader::tests::import_absence_observation_preserves_lookup_order_and_legacy_set`
- `xsh::modules::bytes::tests::byte_constructors_preserve_values_in_shared_bytes`
- `xsh::modules::bytes::tests::from_ints_rejects_an_incorrect_size_before_assuming_initialization`
- `xsh::modules::bytes::tests::read_at_reports_allocation_refusal_before_reading`
- `xsh::modules::bytes::tests::zero_arc_preserves_zero_fill_and_errors`
- `xsh::modules::crypto::sae::tests::group_19_annex_j10`
- `xsh::modules::crypto::sae::tests::group_19_h2e_password_element`
- `xsh::modules::darwin::hv::tests::entitled_binary_runs_a_minimal_guest_stub`
- `xsh::modules::darwin::hv::tests::framework_codes_and_exit_reasons_map_to_the_public_variants`
- `xsh::modules::darwin::hv::tests::page_and_ipa_arguments_are_checked_at_the_page_size`
- `xsh::modules::darwin::hv::tests::register_lists_name_every_variant`
- `xsh::modules::darwin::hv::tests::unknown_handles_fail_as_invalid_before_any_framework_call`
- `xsh::modules::darwin::hv::tests::vm_create_denies_without_the_entitlement_or_builds_one_vm`
- `xsh::modules::darwin::tests::register_names_match_the_registered_enums`
- `xsh::modules::darwin::tests::register_tables_round_trip_their_names`
- `xsh::modules::darwin::unsupported::tests::every_entry_fails_closed_as_unsupported`
- `xsh::prepared_cache::receipt::tests::disabled_detail_finishes_receipt_with_exact_original_suffix`
- `xsh::prepared_cache::receipt::tests::entry_image_detail_canceled_active_snapshot_is_incomplete`
- `xsh::prepared_cache::receipt::tests::entry_image_detail_cap_omits_65th_without_changing_result`
- `xsh::prepared_cache::receipt::tests::entry_image_detail_disabled_returns_original_result`
- `xsh::prepared_cache::receipt::tests::entry_image_detail_serialization_distinguishes_invalid_and_omitted`
- `xsh::prepared_cache::receipt::tests::entry_image_detail_unwind_clears_active_scope`
- `xsh::prepared_cache::receipt::tests::entry_image_ledger_is_exclusive_and_fail_closed`
- `xsh::prepared_cache::receipt::tests::nested_entry_image_detail_is_invalid_without_changing_results`
- `xsh::process::own_rss_observation_tests::own_rss_observation_is_labelled_and_unavailability_is_explicit`
- `xsh::project::tests::observed_config_walk_distinguishes_nonregular_dangling_and_metadata_error`
- `xsh::project::tests::observed_config_walk_uses_the_same_selection_and_stops_at_the_nearest_file`
- `xsh::project::tests::observed_relative_config_walk_records_cwd_and_exhaustion_without_selection`
- `xsh::runtime::eval::appending_to_a_sole_owner_pinned_by_a_cache_weak_moves_the_vector_not_its_buffer`
- `xsh::runtime::eval::indexed::full::formal_bridge::raw_full::image_round_trip::entry_image_detail_keeps_trusted_and_refused_proof_routes_identical`
- `xsh::runtime::eval::indexed::full::formal_bridge::raw_full::image_round_trip::image_symbol_collection_matches_the_clone_based_reference`
- `xsh::runtime::eval::indexed::full::program_image::lazy_image_symbol_reads_match_owned_table_decoding`
- `xsh::runtime::eval::indexed::full::program_image::shapes::semantic_symbol_reads_match_identity_remap_for_each_position_kind`
- `xsh::runtime::eval::indexed::full::program_image::zeroed_bytes_keep_the_arc_slice_image_format`
- `xsh::runtime::eval::indexed::full::structure::forgery_tests::the_structural_pass_refuses_a_symbol_bitmap_that_disagrees_with_the_payload_words`
- `xsh::runtime::eval::indexed::semantic_match::tests::a_lone_map_is_not_pinned_by_the_check`
- `xsh::runtime::eval::indexed::semantic_match::tests::a_long_list_the_walk_declines_is_remembered_after_the_materialized_check`
- `xsh::runtime::eval::indexed::semantic_match::tests::a_restored_entry_validates_the_one_changed_item_before_it_is_trusted`
- `xsh::runtime::eval::indexed::semantic_match::tests::a_restored_map_entry_validates_the_changed_key_and_value`
- `xsh::runtime::eval::indexed::semantic_match::tests::compact_records_fit_by_order_and_extra_fields`
- `xsh::runtime::eval::indexed::semantic_match::tests::scalar_fields_fit_by_their_tag`
- `xsh::runtime::eval::indexed::semantic_match::tests::shared_lists_and_maps_remember_a_check_until_a_write_moves_them`
- `xsh::runtime::eval::indexed::semantic_match::tests::shared_records_remember_a_check_until_a_write_moves_them`
- `xsh::runtime::eval::indexed::semantic_match::tests::wide_compact_records_fit_in_either_order`
- `xsh::runtime::eval::lower::unbound_module_tests::module_reads_as_values_stay_captured`
- `xsh::runtime::eval::lower::unbound_module_tests::nested_module_qualified_calls_need_no_capture`
- `xsh::runtime::eval::lower::unbound_module_tests::qualified_calls_and_constructors_leave_module_bindings_unbound`
- `xsh::runtime::eval::lower::unbound_module_tests::unbound_modules_are_chosen_per_module`
- `xsh::runtime::eval::lowered_ops::slice_tests::zeroed_bytes_compare_by_content_and_copy_only_when_a_view_shares_them`
- `xsh::runtime::eval::lowered_run::bytes_argument_tests::lowered_bytes_zero_and_concat_return_shared_bytes_with_unchanged_errors`
- `xsh::runtime::eval::lowered_run::indexed_run::tests::record_spread_views_maps_and_tags_keep_value_semantics`
- `xsh::runtime::process::own_peak_rss_tests::vmhwm_refuses_truncated_and_non_utf8_records`
- `xsh::runtime::process::own_peak_rss_tests::vmhwm_requires_an_exact_unique_field_and_checked_units`
- `xsh::runtime::process::tests::a_later_stage_with_its_own_cgroup_stops_a_limited_pipeline_before_any_spawn`
- `xsh::runtime::process::tests::wait_children_observes_a_cancellation_recorded_as_the_last_stage_finishes`
- `xsh::runtime_stats::tests::checker_nested_phases_require_complete_nonoverlapping_clock_intervals`
- `xsh::runtime_stats::tests::module_checker_nested_partition_requires_complete_counts_and_sums`
- `xsh::runtime_stats::tests::profile_source_digest_binds_the_embedded_bundle_order_names_and_text`
- `xsh::sema::check::infer_return::tests::reused_dependency_traversal_stacks_preserve_exact_order`
- `xsh::sema::check::module_driver::tests::borrowed_suppressed_transfer_aggregation_matches_owned_last_wins`
- `xsh::sema::check::stream_origins::tests::borrowed_module_origin_publication_matches_owned_last_wins`
- `xsh::version::tests::a_build_without_crabc_names_its_c_library_only`
- `xsh::version::tests::a_crabc_build_info_names_the_crabc_commit_and_sysroot_digest`

### `xsh.suite.crate.xsht.v1`

Manifest sha256 `3a9e614025a3f3823b63601e283083b9f2a88fab21bd5f4cf97964e460d46bc1` (old `efbe7f0e6aa175ff7245d030ec6f7fdd14512ff4ae64d5bbdd7b548bcf894e3a`).

Added (7):

- `xsht::xsht::cli::profile::native::tests::cargo_artifact_selection_ignores_stale_files_and_refuses_ambiguous_or_foreign_artifacts`
- `xsht::xsht::cli::profile::native::tests::native_sample_accounting_reconciles_direct_fallback_unknown_and_dropped`
- `xsht::xsht::cli::profile::native::tests::native_sample_accounting_rejects_wrong_rate_missing_counts_and_unknown_indices`
- `xsht::xsht::cli::profile::native::tests::package_and_process_identity_checks_refuse_changed_sources_binaries_and_revision`
- `xsht::xsht::cli::profile::native::tests::profile_builds_share_profile_and_flags`
- `xsht::xsht::cli::profile::native::tests::stage_receipt_keeps_actual_child_output_and_refuses_stale_logs`
- `xsht::xsht::cli::profile::tests::sampling_comparison_requires_matching_clock_and_reconciled_sample_receipts`

### `xsh.suite.rust.integration.v1`

Manifest sha256 `2540e9e12bf4b06617e129f39b75b770eee6bf15e8770637cad01d2773fcbea9` (old `c3b7c58845ef9f05d1e48ee51fd14fc0993101fe18848161804a7704d3dcb0f7`).

Added (6):

- `integration::grammar::command_statement_separators_and_expression_member_newlines_agree`
- `integration::grammar::context_lookahead_preserves_raw_top_level_line_boundaries`
- `integration::runtime::darwin_hv::darwin_hv_boots_the_xvmm_probe_guest`
- `integration::runtime::modules::bytes_zero_and_concat_allocate_one_buffer`
- `integration::runtime::process::own_rss_observation_preserves_cli_output_and_status`
- `integration::runtime::unix::unix_positioned_fd_io_and_sync`

### `xsh.suite.rust.xshi_cli.v1`

Manifest sha256 `5eec276f4593a25135c7b81e1e69c97e39071737a5c97b9219bd209f3590284d` (old `976b422bce6e8d0d54cc183e5b1588522763c2f8bf8499d292197126a00b8504`).

Added (1):

- `xshi_cli::terminal_storm::termination_signal_does_not_reprint_the_prompt_after_cleanup`

### `xsh.suite.scripts.stdlib.v1`

Manifest sha256 `e6fb37ac582a8ee88af2a3bf248f95871d346d1a1625861bee3711b42d8daecf` (old `7e09a9619caf2dda36730360a6c5417025e8772ed60dbf749459053d1f1132b9`).

Added (49):

- `tests/xsh/stdlib/bytes.xsh::test_mix_signed`
- `tests/xsh/stdlib/cli.xsh::test_cli_applet_accepts_declared_numeric_short_options`
- `tests/xsh/stdlib/compression.xsh::test_compression_in_memory_zstd_refers_back_into_a_prefix`
- `tests/xsh/stdlib/crypto.xsh::test_aes128_cmac_rfc4493`
- `tests/xsh/stdlib/crypto.xsh::test_crypto_aes128_key_unwrap_rfc3394`
- `tests/xsh/stdlib/crypto.xsh::test_crypto_constant_time_equal`
- `tests/xsh/stdlib/crypto.xsh::test_crypto_hmac_sha1_rfc2202_and_fixed_128_bit_tag`
- `tests/xsh/stdlib/crypto.xsh::test_crypto_pbkdf2_hmac_sha1_rfc6070`
- `tests/xsh/stdlib/crypto.xsh::test_sae_group_19_mutual_confirmation`
- `tests/xsh/stdlib/darwin_hv.xsh::test_hv_guest_registers_and_mapping`
- `tests/xsh/stdlib/darwin_hv.xsh::test_hv_surface_without_a_vm`
- `tests/xsh/stdlib/fs_discover.xsh::test_discover_filtered_walk_preserves_discovery_contract`
- `tests/xsh/stdlib/fs_discover.xsh::test_walk_ignore_basenames_are_explicit_and_local`
- `tests/xsh/stdlib/fuzzy.xsh::test_fuzzy_byte_eligibility_and_case_asymmetry`
- `tests/xsh/stdlib/fuzzy.xsh::test_fuzzy_candidate_length_boundary`
- `tests/xsh/stdlib/fuzzy.xsh::test_fuzzy_differential_combinations`
- `tests/xsh/stdlib/fuzzy.xsh::test_fuzzy_differential_fz`
- `tests/xsh/stdlib/fuzzy.xsh::test_fuzzy_scores_and_stable_ranking`
- `tests/xsh/stdlib/html.xsh::html_selects_pinned_static_article_shapes`
- `tests/xsh/stdlib/json.xsh::test_json_project_checks_the_complete_object`
- `tests/xsh/stdlib/json.xsh::test_json_project_skips_only_unselected_values`
- `tests/xsh/stdlib/search.xsh::test_search_can_return_only_first_span`
- `tests/xsh/stdlib/search.xsh::test_search_fixed_binary_and_empty_pattern`
- `tests/xsh/stdlib/search.xsh::test_search_large_stream_and_terminators`
- `tests/xsh/stdlib/search.xsh::test_search_regex_spans_use_byte_offsets`
- `tests/xsh/stdlib/search.xsh::test_search_rejects_invalid_regex`
- `tests/xsh/stdlib/search.xsh::test_search_short_circuit_does_not_read_ahead`
- `tests/xsh/stdlib/search.xsh::test_search_smart_case_distinguishes_syntax_and_literals`
- `tests/xsh/stdlib/search.xsh::test_search_stream_reports_byte_offsets_and_spans`
- `tests/xsh/stdlib/search.xsh::test_search_word_classes_respect_accented_letters`
- `tests/xsh/stdlib/source_count.xsh::test_plain_counts_lines_without_a_phantom_final_record`
- `tests/xsh/stdlib/source_count.xsh::test_plain_counts_markers_as_data`
- `tests/xsh/stdlib/source_count.xsh::test_xsh_counts_comment_shebang_and_multiline_strings`
- `tests/xsh/stdlib/source_count.xsh::test_xsh_differential_fixture`
- `tests/xsh/stdlib/source_count.xsh::test_xsh_differential_stuff_sources`
- `tests/xsh/stdlib/unix.xsh::test_unix_reap_child_events_leaves_the_status_of_a_live_handle`
- `tests/xsh/stdlib/zip.xsh::test_archive_comment_ending_in_an_empty_end_record`
- `tests/xsh/stdlib/zip.xsh::test_archive_comment_with_end_signature`
- `tests/xsh/stdlib/zip.xsh::test_classic_directory_matches_rawzip_listing`
- `tests/xsh/stdlib/zip.xsh::test_directory_finds_prepended_zip`
- `tests/xsh/stdlib/zip.xsh::test_directory_preserves_raw_names_and_comments`
- `tests/xsh/stdlib/zip.xsh::test_empty_directory_and_corruption`
- `tests/xsh/stdlib/zip.xsh::test_entry_extra_and_comment_are_preserved`
- `tests/xsh/stdlib/zip.xsh::test_malformed_zip64_locator_is_corrupt`
- `tests/xsh/stdlib/zip.xsh::test_missing_zip64_metadata_and_multidisk`
- `tests/xsh/stdlib/zip.xsh::test_stored_member_matches_rawzip_with_a_byte_budget`
- `tests/xsh/stdlib/zip.xsh::test_stored_member_rejects_corrupt_and_unsupported_payloads`
- `tests/xsh/stdlib/zip.xsh::test_zip64_directory_and_entry_match_rawzip`
- `tests/xsh/stdlib/zip.xsh::test_zip64_limits_and_truncation`

### `xsh.suite.scripts.top.v1`

Manifest sha256 `0b0998c6ce8002403800192e9752cc47980fce5db42eb94b9a4fbd083f579e62` (old `907f1e431c9e0c06991b8094ad9044595c3ce2ba18849fe577b295244c449394`).

Added (19):

- `tests/xsh/list-splice-proof.xsh::test_a_collected_list_is_spliced_with_its_item_type`
- `tests/xsh/list-splice-proof.xsh::test_a_collected_list_of_another_type_is_not_spliced`
- `tests/xsh/process-duplex.xsh::test_duplex_echo_round_trips_do_not_pay_a_poll_sleep`
- `tests/xsh/profile-compare.xsh::test_profile_compare_keeps_cross_clock_matching_descriptive`
- `tests/xsh/profile-compare.xsh::test_profile_compare_matches_qualified_same_clock_sampling_by_location`
- `tests/xsh/pure-error-return-domains.xsh::direct_propagation_checks_the_declared_error_payload`
- `tests/xsh/run-cpumax.xsh::test_a_child_that_forks_at_once_shares_its_limit`
- `tests/xsh/run-cpumax.xsh::test_a_deadline_seen_by_a_wait_over_handles_ends_what_left_the_group`
- `tests/xsh/run-cpumax.xsh::test_a_later_cpu_limit_removes_the_scope_a_background_child_left`
- `tests/xsh/run-cpumax.xsh::test_a_limited_pipeline_aborted_at_its_second_stage_leaves_no_scope`
- `tests/xsh/run-cpumax.xsh::test_a_relative_cgroup_root_holds_for_a_command_in_another_directory`
- `tests/xsh/run-cpumax.xsh::test_a_timeout_ends_what_left_the_limited_group`
- `tests/xsh/run-cpumax.xsh::test_canceling_a_limited_command_ends_what_left_its_group`
- `tests/xsh/run-cpumax.xsh::test_cpu_limit_joins_before_the_program_starts`
- `tests/xsh/run-cpumax.xsh::test_cpu_limit_rejects_an_explicit_cgroup`
- `tests/xsh/run-cpumax.xsh::test_unix_spawn_rejects_an_unowned_cpu_limit`
- `tests/xsh/signal-hooks.xsh::test_signal_action_set_by_a_hook_applies_to_a_signal_sent_to_itself`
- `tests/xsh/xsh-cli.xsh::test_xsh_prints_its_build_info_as_a_machine_readable_line`
- `tests/xsh/xsht-help.xsh::xsht_reports_its_build_info_and_lists_the_option`

Removed (1):

- `tests/xsh/profile-compare.xsh::test_profile_compare_matches_a_qualified_sampling_site_by_location`


## Oracle comparison (old df05e890 receipts vs new c7b600606 receipts)

Old receipts: `campaign/cases/oracle/archive/df05e890/<case>.json` (recorded 2026-12-29,
epoch `darwin27.3.1-26C91`, revision `df05e890`). New receipts:
`campaign/cases/oracle/<case>.json` (same epoch `darwin27.3.1-26C91`, recorded 2027-01-02 on
`sentry`, revision `c7b600606`).

| case | old per-test counts | new per-test counts | ID set | outcome changes on shared IDs |
|---|---|---|---|---|
| `xsh.suite.crate.graviola-cpu.v1` | passed=2 | passed=2 | same | 0 |
| `xsh.suite.crate.oxish-client.v1` | passed=124, skipped=5 | passed=124, skipped=5 | same | 0 |
| `xsh.suite.crate.xsh-allocator.v1` | passed=46 | passed=46 | same | 0 |
| `xsh.suite.crate.xsh-archive.v1` | passed=118 | passed=118 | same | 0 |
| `xsh.suite.crate.xsh-fs.v1` | passed=61 | passed=61 | same | 0 |
| `xsh.suite.crate.xsh-fuzz.v1` | passed=36, failed=1 | passed=36, failed=1 | same | 0 |
| `xsh.suite.crate.xsh-net.v1` | passed=78 | passed=78 | same | 0 |
| `xsh.suite.crate.xsh-registry.v1` | passed=29 | passed=29 | same | 0 |
| `xsh.suite.crate.xsh-root.v1` | passed=31 | passed=31 | same | 0 |
| `xsh.suite.crate.xsh.v1` | passed=3778, skipped=17 | passed=3841, skipped=17 | +63 / −0 | 0 |
| `xsh.suite.crate.xshi.v1` | passed=360 | passed=360 | same | 0 |
| `xsh.suite.crate.xsht.v1` | passed=653, skipped=3 | passed=660, skipped=3 | +7 / −0 | 0 |
| `xsh.suite.rust.ambient_fs_policy.v1` | passed=2 | passed=2 | same | 0 |
| `xsh.suite.rust.core_compat_boundaries.v1` | passed=14 | passed=14 | same | 0 |
| `xsh.suite.rust.core_compat_extra.v1` | passed=42, skipped=2 | passed=42, skipped=2 | same | 0 |
| `xsh.suite.rust.fs_transfer.v1` | passed=85 | passed=85 | same | 0 |
| `xsh.suite.rust.integration.v1` | passed=358, skipped=2 | passed=364, skipped=2 | +6 / −0 | 0 |
| `xsh.suite.rust.linux_priv.v1` | — | — | same | 0 |
| `xsh.suite.rust.symbol_plateau.v1` | passed=1 | passed=1 | same | 0 |
| `xsh.suite.rust.xshi_cli.v1` | passed=16 | passed=17 | +1 / −0 | 0 |
| `xsh.suite.rust.xshi_parity.v1` | passed=377 | passed=377 | same | 0 |
| `xsh.suite.scripts.spec.v1` | passed=79 | passed=79 | same | 0 |
| `xsh.suite.scripts.stdlib.v1` | passed=1428, skipped=231 | passed=1472, skipped=236 | +49 / −0 | 1 |
| `xsh.suite.scripts.top.v1` | passed=5233, skipped=58 | passed=5241, skipped=68 | +19 / −1 | 0 |

### New IDs and their new outcome


#### `xsh.suite.crate.xsh.v1`

- `xsh::loader::tests::import_absence_observation_preserves_lookup_order_and_legacy_set`: `passed`
- `xsh::modules::bytes::tests::byte_constructors_preserve_values_in_shared_bytes`: `passed`
- `xsh::modules::bytes::tests::from_ints_rejects_an_incorrect_size_before_assuming_initialization`: `passed`
- `xsh::modules::bytes::tests::read_at_reports_allocation_refusal_before_reading`: `passed`
- `xsh::modules::bytes::tests::zero_arc_preserves_zero_fill_and_errors`: `passed`
- `xsh::modules::crypto::sae::tests::group_19_annex_j10`: `passed`
- `xsh::modules::crypto::sae::tests::group_19_h2e_password_element`: `passed`
- `xsh::modules::darwin::hv::tests::entitled_binary_runs_a_minimal_guest_stub`: `passed`
- `xsh::modules::darwin::hv::tests::framework_codes_and_exit_reasons_map_to_the_public_variants`: `passed`
- `xsh::modules::darwin::hv::tests::page_and_ipa_arguments_are_checked_at_the_page_size`: `passed`
- `xsh::modules::darwin::hv::tests::register_lists_name_every_variant`: `passed`
- `xsh::modules::darwin::hv::tests::unknown_handles_fail_as_invalid_before_any_framework_call`: `passed`
- `xsh::modules::darwin::hv::tests::vm_create_denies_without_the_entitlement_or_builds_one_vm`: `passed`
- `xsh::modules::darwin::tests::register_names_match_the_registered_enums`: `passed`
- `xsh::modules::darwin::tests::register_tables_round_trip_their_names`: `passed`
- `xsh::modules::darwin::unsupported::tests::every_entry_fails_closed_as_unsupported`: `passed`
- `xsh::prepared_cache::receipt::tests::disabled_detail_finishes_receipt_with_exact_original_suffix`: `passed`
- `xsh::prepared_cache::receipt::tests::entry_image_detail_canceled_active_snapshot_is_incomplete`: `passed`
- `xsh::prepared_cache::receipt::tests::entry_image_detail_cap_omits_65th_without_changing_result`: `passed`
- `xsh::prepared_cache::receipt::tests::entry_image_detail_disabled_returns_original_result`: `passed`
- `xsh::prepared_cache::receipt::tests::entry_image_detail_serialization_distinguishes_invalid_and_omitted`: `passed`
- `xsh::prepared_cache::receipt::tests::entry_image_detail_unwind_clears_active_scope`: `passed`
- `xsh::prepared_cache::receipt::tests::entry_image_ledger_is_exclusive_and_fail_closed`: `passed`
- `xsh::prepared_cache::receipt::tests::nested_entry_image_detail_is_invalid_without_changing_results`: `passed`
- `xsh::process::own_rss_observation_tests::own_rss_observation_is_labelled_and_unavailability_is_explicit`: `passed`
- `xsh::project::tests::observed_config_walk_distinguishes_nonregular_dangling_and_metadata_error`: `passed`
- `xsh::project::tests::observed_config_walk_uses_the_same_selection_and_stops_at_the_nearest_file`: `passed`
- `xsh::project::tests::observed_relative_config_walk_records_cwd_and_exhaustion_without_selection`: `passed`
- `xsh::runtime::eval::appending_to_a_sole_owner_pinned_by_a_cache_weak_moves_the_vector_not_its_buffer`: `passed`
- `xsh::runtime::eval::indexed::full::formal_bridge::raw_full::image_round_trip::entry_image_detail_keeps_trusted_and_refused_proof_routes_identical`: `passed`
- `xsh::runtime::eval::indexed::full::formal_bridge::raw_full::image_round_trip::image_symbol_collection_matches_the_clone_based_reference`: `passed`
- `xsh::runtime::eval::indexed::full::program_image::lazy_image_symbol_reads_match_owned_table_decoding`: `passed`
- `xsh::runtime::eval::indexed::full::program_image::shapes::semantic_symbol_reads_match_identity_remap_for_each_position_kind`: `passed`
- `xsh::runtime::eval::indexed::full::program_image::zeroed_bytes_keep_the_arc_slice_image_format`: `passed`
- `xsh::runtime::eval::indexed::full::structure::forgery_tests::the_structural_pass_refuses_a_symbol_bitmap_that_disagrees_with_the_payload_words`: `passed`
- `xsh::runtime::eval::indexed::semantic_match::tests::a_lone_map_is_not_pinned_by_the_check`: `passed`
- `xsh::runtime::eval::indexed::semantic_match::tests::a_long_list_the_walk_declines_is_remembered_after_the_materialized_check`: `passed`
- `xsh::runtime::eval::indexed::semantic_match::tests::a_restored_entry_validates_the_one_changed_item_before_it_is_trusted`: `passed`
- `xsh::runtime::eval::indexed::semantic_match::tests::a_restored_map_entry_validates_the_changed_key_and_value`: `passed`
- `xsh::runtime::eval::indexed::semantic_match::tests::compact_records_fit_by_order_and_extra_fields`: `passed`
- `xsh::runtime::eval::indexed::semantic_match::tests::scalar_fields_fit_by_their_tag`: `passed`
- `xsh::runtime::eval::indexed::semantic_match::tests::shared_lists_and_maps_remember_a_check_until_a_write_moves_them`: `passed`
- `xsh::runtime::eval::indexed::semantic_match::tests::shared_records_remember_a_check_until_a_write_moves_them`: `passed`
- `xsh::runtime::eval::indexed::semantic_match::tests::wide_compact_records_fit_in_either_order`: `passed`
- `xsh::runtime::eval::lower::unbound_module_tests::module_reads_as_values_stay_captured`: `passed`
- `xsh::runtime::eval::lower::unbound_module_tests::nested_module_qualified_calls_need_no_capture`: `passed`
- `xsh::runtime::eval::lower::unbound_module_tests::qualified_calls_and_constructors_leave_module_bindings_unbound`: `passed`
- `xsh::runtime::eval::lower::unbound_module_tests::unbound_modules_are_chosen_per_module`: `passed`
- `xsh::runtime::eval::lowered_ops::slice_tests::zeroed_bytes_compare_by_content_and_copy_only_when_a_view_shares_them`: `passed`
- `xsh::runtime::eval::lowered_run::bytes_argument_tests::lowered_bytes_zero_and_concat_return_shared_bytes_with_unchanged_errors`: `passed`
- `xsh::runtime::eval::lowered_run::indexed_run::tests::record_spread_views_maps_and_tags_keep_value_semantics`: `passed`
- `xsh::runtime::process::own_peak_rss_tests::vmhwm_refuses_truncated_and_non_utf8_records`: `passed`
- `xsh::runtime::process::own_peak_rss_tests::vmhwm_requires_an_exact_unique_field_and_checked_units`: `passed`
- `xsh::runtime::process::tests::a_later_stage_with_its_own_cgroup_stops_a_limited_pipeline_before_any_spawn`: `passed`
- `xsh::runtime::process::tests::wait_children_observes_a_cancellation_recorded_as_the_last_stage_finishes`: `passed`
- `xsh::runtime_stats::tests::checker_nested_phases_require_complete_nonoverlapping_clock_intervals`: `passed`
- `xsh::runtime_stats::tests::module_checker_nested_partition_requires_complete_counts_and_sums`: `passed`
- `xsh::runtime_stats::tests::profile_source_digest_binds_the_embedded_bundle_order_names_and_text`: `passed`
- `xsh::sema::check::infer_return::tests::reused_dependency_traversal_stacks_preserve_exact_order`: `passed`
- `xsh::sema::check::module_driver::tests::borrowed_suppressed_transfer_aggregation_matches_owned_last_wins`: `passed`
- `xsh::sema::check::stream_origins::tests::borrowed_module_origin_publication_matches_owned_last_wins`: `passed`
- `xsh::version::tests::a_build_without_crabc_names_its_c_library_only`: `passed`
- `xsh::version::tests::a_crabc_build_info_names_the_crabc_commit_and_sysroot_digest`: `passed`

#### `xsh.suite.crate.xsht.v1`

- `xsht::xsht::cli::profile::native::tests::cargo_artifact_selection_ignores_stale_files_and_refuses_ambiguous_or_foreign_artifacts`: `passed`
- `xsht::xsht::cli::profile::native::tests::native_sample_accounting_reconciles_direct_fallback_unknown_and_dropped`: `passed`
- `xsht::xsht::cli::profile::native::tests::native_sample_accounting_rejects_wrong_rate_missing_counts_and_unknown_indices`: `passed`
- `xsht::xsht::cli::profile::native::tests::package_and_process_identity_checks_refuse_changed_sources_binaries_and_revision`: `passed`
- `xsht::xsht::cli::profile::native::tests::profile_builds_share_profile_and_flags`: `passed`
- `xsht::xsht::cli::profile::native::tests::stage_receipt_keeps_actual_child_output_and_refuses_stale_logs`: `passed`
- `xsht::xsht::cli::profile::tests::sampling_comparison_requires_matching_clock_and_reconciled_sample_receipts`: `passed`

#### `xsh.suite.rust.integration.v1`

- `integration::grammar::command_statement_separators_and_expression_member_newlines_agree`: `passed`
- `integration::grammar::context_lookahead_preserves_raw_top_level_line_boundaries`: `passed`
- `integration::runtime::darwin_hv::darwin_hv_boots_the_xvmm_probe_guest`: `passed`
- `integration::runtime::modules::bytes_zero_and_concat_allocate_one_buffer`: `passed`
- `integration::runtime::process::own_rss_observation_preserves_cli_output_and_status`: `passed`
- `integration::runtime::unix::unix_positioned_fd_io_and_sync`: `passed`

#### `xsh.suite.rust.xshi_cli.v1`

- `xshi_cli::terminal_storm::termination_signal_does_not_reprint_the_prompt_after_cleanup`: `passed`

#### `xsh.suite.scripts.stdlib.v1`

- `tests/xsh/stdlib/bytes.xsh::test_mix_signed`: `passed`
- `tests/xsh/stdlib/cli.xsh::test_cli_applet_accepts_declared_numeric_short_options`: `passed`
- `tests/xsh/stdlib/compression.xsh::test_compression_in_memory_zstd_refers_back_into_a_prefix`: `passed`
- `tests/xsh/stdlib/crypto.xsh::test_aes128_cmac_rfc4493`: `passed`
- `tests/xsh/stdlib/crypto.xsh::test_crypto_aes128_key_unwrap_rfc3394`: `passed`
- `tests/xsh/stdlib/crypto.xsh::test_crypto_constant_time_equal`: `passed`
- `tests/xsh/stdlib/crypto.xsh::test_crypto_hmac_sha1_rfc2202_and_fixed_128_bit_tag`: `passed`
- `tests/xsh/stdlib/crypto.xsh::test_crypto_pbkdf2_hmac_sha1_rfc6070`: `passed`
- `tests/xsh/stdlib/crypto.xsh::test_sae_group_19_mutual_confirmation`: `passed`
- `tests/xsh/stdlib/darwin_hv.xsh::test_hv_guest_registers_and_mapping`: `skipped`
- `tests/xsh/stdlib/darwin_hv.xsh::test_hv_surface_without_a_vm`: `passed`
- `tests/xsh/stdlib/fs_discover.xsh::test_discover_filtered_walk_preserves_discovery_contract`: `skipped`
- `tests/xsh/stdlib/fs_discover.xsh::test_walk_ignore_basenames_are_explicit_and_local`: `passed`
- `tests/xsh/stdlib/fuzzy.xsh::test_fuzzy_byte_eligibility_and_case_asymmetry`: `passed`
- `tests/xsh/stdlib/fuzzy.xsh::test_fuzzy_candidate_length_boundary`: `passed`
- `tests/xsh/stdlib/fuzzy.xsh::test_fuzzy_differential_combinations`: `skipped`
- `tests/xsh/stdlib/fuzzy.xsh::test_fuzzy_differential_fz`: `skipped`
- `tests/xsh/stdlib/fuzzy.xsh::test_fuzzy_scores_and_stable_ranking`: `passed`
- `tests/xsh/stdlib/html.xsh::html_selects_pinned_static_article_shapes`: `passed`
- `tests/xsh/stdlib/json.xsh::test_json_project_checks_the_complete_object`: `passed`
- `tests/xsh/stdlib/json.xsh::test_json_project_skips_only_unselected_values`: `passed`
- `tests/xsh/stdlib/search.xsh::test_search_can_return_only_first_span`: `passed`
- `tests/xsh/stdlib/search.xsh::test_search_fixed_binary_and_empty_pattern`: `passed`
- `tests/xsh/stdlib/search.xsh::test_search_large_stream_and_terminators`: `passed`
- `tests/xsh/stdlib/search.xsh::test_search_regex_spans_use_byte_offsets`: `passed`
- `tests/xsh/stdlib/search.xsh::test_search_rejects_invalid_regex`: `passed`
- `tests/xsh/stdlib/search.xsh::test_search_short_circuit_does_not_read_ahead`: `passed`
- `tests/xsh/stdlib/search.xsh::test_search_smart_case_distinguishes_syntax_and_literals`: `passed`
- `tests/xsh/stdlib/search.xsh::test_search_stream_reports_byte_offsets_and_spans`: `passed`
- `tests/xsh/stdlib/search.xsh::test_search_word_classes_respect_accented_letters`: `passed`
- `tests/xsh/stdlib/source_count.xsh::test_plain_counts_lines_without_a_phantom_final_record`: `passed`
- `tests/xsh/stdlib/source_count.xsh::test_plain_counts_markers_as_data`: `passed`
- `tests/xsh/stdlib/source_count.xsh::test_xsh_counts_comment_shebang_and_multiline_strings`: `passed`
- `tests/xsh/stdlib/source_count.xsh::test_xsh_differential_fixture`: `skipped`
- `tests/xsh/stdlib/source_count.xsh::test_xsh_differential_stuff_sources`: `skipped`
- `tests/xsh/stdlib/unix.xsh::test_unix_reap_child_events_leaves_the_status_of_a_live_handle`: `passed`
- `tests/xsh/stdlib/zip.xsh::test_archive_comment_ending_in_an_empty_end_record`: `passed`
- `tests/xsh/stdlib/zip.xsh::test_archive_comment_with_end_signature`: `passed`
- `tests/xsh/stdlib/zip.xsh::test_classic_directory_matches_rawzip_listing`: `passed`
- `tests/xsh/stdlib/zip.xsh::test_directory_finds_prepended_zip`: `passed`
- `tests/xsh/stdlib/zip.xsh::test_directory_preserves_raw_names_and_comments`: `passed`
- `tests/xsh/stdlib/zip.xsh::test_empty_directory_and_corruption`: `passed`
- `tests/xsh/stdlib/zip.xsh::test_entry_extra_and_comment_are_preserved`: `passed`
- `tests/xsh/stdlib/zip.xsh::test_malformed_zip64_locator_is_corrupt`: `passed`
- `tests/xsh/stdlib/zip.xsh::test_missing_zip64_metadata_and_multidisk`: `passed`
- `tests/xsh/stdlib/zip.xsh::test_stored_member_matches_rawzip_with_a_byte_budget`: `passed`
- `tests/xsh/stdlib/zip.xsh::test_stored_member_rejects_corrupt_and_unsupported_payloads`: `passed`
- `tests/xsh/stdlib/zip.xsh::test_zip64_directory_and_entry_match_rawzip`: `passed`
- `tests/xsh/stdlib/zip.xsh::test_zip64_limits_and_truncation`: `passed`

#### `xsh.suite.scripts.top.v1`

- `tests/xsh/list-splice-proof.xsh::test_a_collected_list_is_spliced_with_its_item_type`: `passed`
- `tests/xsh/list-splice-proof.xsh::test_a_collected_list_of_another_type_is_not_spliced`: `passed`
- `tests/xsh/process-duplex.xsh::test_duplex_echo_round_trips_do_not_pay_a_poll_sleep`: `passed`
- `tests/xsh/profile-compare.xsh::test_profile_compare_keeps_cross_clock_matching_descriptive`: `passed`
- `tests/xsh/profile-compare.xsh::test_profile_compare_matches_qualified_same_clock_sampling_by_location`: `passed`
- `tests/xsh/pure-error-return-domains.xsh::direct_propagation_checks_the_declared_error_payload`: `passed`
- `tests/xsh/run-cpumax.xsh::test_a_child_that_forks_at_once_shares_its_limit`: `skipped`
- `tests/xsh/run-cpumax.xsh::test_a_deadline_seen_by_a_wait_over_handles_ends_what_left_the_group`: `skipped`
- `tests/xsh/run-cpumax.xsh::test_a_later_cpu_limit_removes_the_scope_a_background_child_left`: `skipped`
- `tests/xsh/run-cpumax.xsh::test_a_limited_pipeline_aborted_at_its_second_stage_leaves_no_scope`: `skipped`
- `tests/xsh/run-cpumax.xsh::test_a_relative_cgroup_root_holds_for_a_command_in_another_directory`: `skipped`
- `tests/xsh/run-cpumax.xsh::test_a_timeout_ends_what_left_the_limited_group`: `skipped`
- `tests/xsh/run-cpumax.xsh::test_canceling_a_limited_command_ends_what_left_its_group`: `skipped`
- `tests/xsh/run-cpumax.xsh::test_cpu_limit_joins_before_the_program_starts`: `skipped`
- `tests/xsh/run-cpumax.xsh::test_cpu_limit_rejects_an_explicit_cgroup`: `skipped`
- `tests/xsh/run-cpumax.xsh::test_unix_spawn_rejects_an_unowned_cpu_limit`: `skipped`
- `tests/xsh/signal-hooks.xsh::test_signal_action_set_by_a_hook_applies_to_a_signal_sent_to_itself`: `passed`
- `tests/xsh/xsh-cli.xsh::test_xsh_prints_its_build_info_as_a_machine_readable_line`: `passed`
- `tests/xsh/xsht-help.xsh::xsht_reports_its_build_info_and_lists_the_option`: `passed`

### Removed IDs and their old outcome


#### `xsh.suite.scripts.top.v1`

- `tests/xsh/profile-compare.xsh::test_profile_compare_matches_a_qualified_sampling_site_by_location`: old outcome `passed`

### Outcome changes on shared IDs


#### `xsh.suite.scripts.stdlib.v1`

- `tests/xsh/stdlib/tty_prims.xsh::test_open_fd_flags_are_a_closed_set_and_reach_open`: `skipped` → `passed`


No new test failed. The one outcome change on a shared ID is
`tests/xsh/stdlib/tty_prims.xsh::test_open_fd_flags_are_a_closed_set_and_reach_open`:
`skipped` → `passed`. That test skips when `unix.open_fd(file, flags: ["direct"])` cannot
open a file in `TMPDIR` with `O_DIRECT` (it was `skipped` in both archived revisions,
`cbfcff17` and `df05e890`); in this run the `O_DIRECT` open succeeded in the run's
`$HOME/xsh-ot` scratch and the test ran to completion. `tests/xsh/stdlib/tty_prims.xsh` is
unchanged between the pins — an environment-dependent skip (filesystem `O_DIRECT`
acceptance), not a revision behavior change. `xsh.suite.crate.xsh-fuzz.v1`
keeps its one pre-existing failure on the same ID
(`xsh-fuzz::generator::tests::signed_zero_equality_witnesses_are_filled_into_generated_assertions`,
the macOS-pinned-source failure recorded at cbfcff17 and df05e890).

### New tests that skip on the native oracle

- `tests/xsh/stdlib/darwin_hv.xsh::test_hv_guest_registers_and_mapping` — skipped (the test skips
  when `darwin.hv_vm_create` is denied/unavailable without the `com.apple.security.hypervisor`
  entitlement or nested virtualization).
- `tests/xsh/stdlib/fs_discover.xsh::test_discover_filtered_walk_preserves_discovery_contract` —
  skipped.
- `tests/xsh/stdlib/fuzzy.xsh::test_fuzzy_differential_combinations` and
  `test_fuzzy_differential_fz` — skipped (differential harnesses needing external `fz`/fixture
  tooling).
- `tests/xsh/stdlib/source_count.xsh::test_xsh_differential_fixture` and
  `test_xsh_differential_stuff_sources` — skipped.
- `tests/xsh/run-cpumax.xsh` ×10 new tests — skipped (Linux cgroup tests; macOS has no cgroup v2
  scope).

## Release fixture and release receipts

- `campaign/cases/fixtures/release/xsh-release-c7b6006068c183d49c1b57be0e878270c2543d17-aarch64-apple-darwin`
  replaced the df05e890 fixture: strict-closure `--profile dist` build of the exact
  `c7b600606` tree in the Linux arm64 container `xsh781-rel` (`xsh-test:latest`, Zig 0.17.1,
  `qualification/release/build-release.sh` + `qualification/release/package-release.py` /
  `verify-artifacts.py`). Artifact 24,557,344 B sha256
  `27caad7ce0077e65a5f5b40770d8427e819f0ea7603e85ea34d8c98ba2910c36`; sidecar `.sha256`
  `a10ad97d…`; `dist/SHA256SUMS` `03807a8c…` lists the platform archive `xsh-release-c7b600606…-aarch64-apple-darwin.tar.xz`
  (18,118,752 B sha256 `c66b3388…`). `xsht` 34,564,176 B sha256 `477c13f4…`, `core-release-c7b600606….tar.xz`
  1,034,204 B sha256 `2731a90e…`.
- Strict closure audit (`payload-from-dist.py` + `relink/check-closure.py`): `xsh` 386 imports,
  0 dynamic-lookup: CoreFoundation 23, Hypervisor 21 (new), Security 14, libSystem 328
  (previously 380 total: 23 + 14 + 343 libSystem). `xsht` 365 imports, 0 dynamic-lookup.
- New allowlist: the revision links `-framework Hypervisor` for `darwin.hv`
  (`src/modules/darwin/hv.rs`); the first strict dist link failed with
  `error: unable to find system framework "Hypervisor"`. Added
  `toolchain/relink/symbols/Hypervisor.txt` with exactly the 21 `hv_*` link imports (GIC entry
  points are resolved with `dlsym` at run time), its generated stub
  `toolchain/relink/stubs/System/Library/Frameworks/Hypervisor.framework/Hypervisor.tbd`,
  `check-closure.py` allowlist group and `run-case.py` `EXPECTED_ALLOWLIST` `Hypervisor: 21`.
  `gen-stubs.py --check` is ok; the rebuilt binary's Hypervisor import set equals the allowlist
  exactly (21 symbols).
- `xsh.release.pipeline.v1`, `xsh.release.parity.v1` and `xsh.release.native_hardware.v1` oracle
  receipts re-recorded on the new epoch/host: all `pass_release`; the policy invariants carry
  the new allowlist `Hypervisor: 21` alongside `Security: 14`, `CoreFoundation: 23`, `libiconv: 0`.
  The upstream release pipeline changed between the pins: the Darwin package job moved from
  `.github/workflows/release.yml` to `.github/workflows/release-darwin.yml` (workflow_dispatch
  with `sha` input; `RELEASE_TAG: release-${{ inputs.sha }}`, `/usr/bin/time -l cargo dev dist
  --target aarch64-apple-darwin --docker never --ci`, `cargo dev release test-runner darwin`,
  `cargo dev release smoke`, `cargo dev release package`, then `cargo dev release add-darwin` in
  the publish job). `check_policy_invariants` reads the new file and checks the same commands
  there plus the new tag and `add-darwin` steps; all 23 checks are true.
- `xsh.release.native_hardware.v1` native receipt `campaign/cases/oracle/xsh.release.native_hardware.v1.release-receipt.json`
  recorded on sentry: the artifact runs natively and prints the frozen workload stdout sha256
  `6a39b667df3b57d6678e34a16922c4d48e419f88bbcb06e1b0c2470411fae82b` (`--startup` and
  `xshi --no-config -c "echo ok"` clean).
- `build.xsh_release.v1` oracle receipt re-recorded on the new revision: the frozen
  cross-build (`campaign/cases/fixtures/buildxsh/build.sh`, `--release` profile, Zig/Zig-as-CC)
  succeeded on sentry with `CC=clang` and the same workload stdout sha256 `6a39b667…`.

## Procedure notes

- **mtime-stale rebuild.** `git archive` gives every file the commit timestamp; extracting the
  new tree over an existing checkout whose `target/` was built later leaves the changed files
  with older mtimes than the cargo fingerprints, and cargo reports the build fresh without
  recompiling. A rebuild of a re-extracted tree must touch the changed files (or extract into a
  clean directory) first. Observed: the second listing pass reused the old `xsh` binary until the
  13 changed files of `c7b600606` over `941d713b5` were touched.
- **Hypervisor.framework allowlist.** See the release section: the new `darwin.hv` module adds a
  `-framework Hypervisor` link import; the strict-closure design required a new allowlist/stub
  before the dist link could pass.

## Preservation of df05e890 evidence

All superseded `df05e890` receipts are preserved unedited under
`campaign/cases/oracle/archive/df05e890/` (24 `xsh.suite.*`, 3 `xsh.release.*`, the
native-hardware release receipt, `build.xsh_release.v1`, a 28-row `index.tsv` copy and README).
**No further qualification cycles are run on `df05e890`** — the frozen corpus is `c7b600606`
from here on. Historical docs that describe earlier freezes (F3/F4 qualification records,
dev-evidence) stay as recorded and are not rewritten.

## Digests

- old source archive: 23,730,669 B sha256 `8786d24b3b0d3221812372c4093e9c28d6e6aa33ef24c9bb3b2a24b26ecea89a`
- new source archive: 24,142,661 B sha256 `43a97c37c7e0c49b2642a789bdf7c8f6d4c87e14df5ad869688a38279cc40fca`
- new manifests: `qualification/xsh/manifests/index.tsv`
- new release fixture: `campaign/cases/fixtures/release/xsh-release-c7b6006068c183d49c1b57be0e878270c2543d17-aarch64-apple-darwin`
  24,557,344 B sha256 `27caad7ce0077e65a5f5b40770d8427e819f0ea7603e85ea34d8c98ba2910c36`
- new oracle receipts: `campaign/cases/oracle/index.tsv` (epoch `darwin27.3.1-26C91`)
- baseline: `campaign/baseline/baseline.json` (regenerated)
