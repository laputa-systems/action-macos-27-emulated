# XSH workload revision advance — `cbfcff17` → `df05e890cc1d518343944e3108c311a11b852ac7` (df05e890)

Owner steering (approved by Chief of Staff, 2026-12-29; work request F4-18): qualify and
merge XSH PR #1815, then formally advance the frozen XSH workload revision, establish a new
native oracle and compare the old and new workload revisions explicitly. Preserve the
historical evidence, but stop spending qualification cycles on obsolete behavior.

This lane does the corpus re-pin (source archive, per-case manifests, suite ledgers,
release fixture, oracle receipts, baseline). The runtime promotion and the both-runner
qualification gate are the captain's; the runtime pin, fork pins and the candidate are not
touched here.

## Revision

| | old | new |
|---|---|---|
| `workload-xsh` | `laputa-systems/xsh@cbfcff1791a41ceecc43db100081303af6355549` | `laputa-systems/xsh@df05e890cc1d518343944e3108c311a11b852ac7` |
| XSH master head | `cbfcff1791a41ceecc43db100081303af6355549` (master head at F0 freeze) | `df05e890cc1d518343944e3108c311a11b852ac7` (first `origin/master` commit containing PR #1815 `edb2fe3e1`) |
| source archive `campaign/cases/fixtures/buildxsh/xsh-src.tar.gz` | 23,344,760 B sha256 `48f548139f1f8f88fa2d644e48a629afeecabb4680f77608eb8e6251891cc7b2` | 23,730,669 B sha256 `8786d24b3b0d3221812372c4093e9c28d6e6aa33ef24c9bb3b2a24b26ecea89a` |
| archive generation | `git archive --format=tar cbfcff17` | `git -C ~/repos/laputa-systems/xsh archive --format=tar df05e890cc1d518343944e3108c311a11b852ac7 \| gzip -n` |

Verification: `git -C ~/repos/laputa-systems/xsh merge-base --is-ancestor
edb2fe3e1503a46e87f546eaf57accfe3cc1d18d df05e890cc1d518343944e3108c311a11b852ac7` exits 0. PR #1815 (`fix/stdin-pump-starvation`, the
Darwin-only `sigwait` signal-relay race in `src/runtime/process.rs`) is contained in this
revision. LICENSE at the new revision is byte-identical (`5f4c342289f94a4d110aadbf35f3ca4a49c76ce92301c8524078499e31bd722c`, MIT).

## Oracle epoch

The revision advance lands together with the oracle-epoch advance `darwin27.3-26C62` → `darwin27.3.1-26C91`
(the oracle host was upgraded in place; `campaign/preflight/oracle-epoch-darwin27.3-26C91.md`).
Old receipts below are the archived cbfcff17 receipts on the old epoch; new receipts are
recorded on the new epoch with the new revision. The two changes are distinguishable:
manifest test-ID set changes belong to the **revision** change, and the non-XSH epoch
comparison is in the epoch doc; for the XSH cases both changed together, so outcome
changes are attributed per test: an outcome change on a test ID that exists in both
manifests is a behavior change of the pinned workload under the new revision (the epoch
point release changed no XSH behavior elsewhere; see the epoch doc).

## Commands run

```sh
git -C ~/repos/laputa-systems/xsh fetch origin refs/heads/master:refs/remotes/origin/master
git -C ~/repos/laputa-systems/xsh merge-base --is-ancestor edb2fe3e1503a46e87f546eaf57accfe3cc1d18d df05e890cc1d518343944e3108c311a11b852ac7
git -C ~/repos/laputa-systems/xsh archive --format=tar df05e890cc1d518343944e3108c311a11b852ac7 | gzip -n > campaign/cases/fixtures/buildxsh/xsh-src.tar.gz
shasum -a 256 campaign/cases/fixtures/buildxsh/xsh-src.tar.gz
# native macOS verification-profile build + listing at /private/tmp/xsh-oracle/src (short canonical path)
sh qualification/xsh/scripts/oracle_run.sh <case_id> <outdir>   # extracts+builds pinned archive when absent
python3 qualification/xsh/scripts/collect_manifests.py --source /private/tmp/xsh-oracle/src \
    --artifacts /private/tmp/xsh-oracle/artifacts.jsonl --xsht /private/tmp/xsh-oracle/src/target/verification/xsht \
    --out qualification/xsh/manifests
# release fixture: strict dist build in the Linux arm64 dev container f2-dev, exact R_new tree
sh qualification/release/build-release.sh /tmp/xsh-rel/src /tmp/xsh-rel/relink
python3 qualification/release/package-release.py package --root /tmp/xsh-rel/src --tag release-df05e890cc1d518343944e3108c311a11b852ac7
python3 qualification/release/package-release.py validate --root /tmp/xsh-rel/src --tag release-df05e890cc1d518343944e3108c311a11b852ac7 --targets aarch64-apple-darwin
python3 qualification/release/package-release.py core --root /tmp/xsh-rel/src --tag release-df05e890cc1d518343944e3108c311a11b852ac7
python3 qualification/release/package-release.py archive --root /tmp/xsh-rel/src --tag release-df05e890cc1d518343944e3108c311a11b852ac7 --targets aarch64-apple-darwin
python3 qualification/release/verify-artifacts.py /tmp/xsh-rel/src/dist --tag release-df05e890cc1d518343944e3108c311a11b852ac7 --core-root /tmp/xsh-rel/src
python3 qualification/release/run-case.py --case xsh.release.native_hardware.v1 --target oracle --out <tmp> \
    --artifact campaign/cases/fixtures/release/xsh-release-df05e890cc1d518343944e3108c311a11b852ac7-aarch64-apple-darwin \
    --receipt campaign/cases/oracle/xsh.release.native_hardware.v1.release-receipt.json --work-dir .work/tmp/release-oracle
python3 tools/eval/run.py oracle --force --cases 'build.xsh_release.v1,xsh.release.*,xsh.suite.*'
python3 tools/eval/run.py baseline --force --preserve-accepted
python3 tools/eval/run.py manifest
python3 tools/eval/run.py preflight
```

## Manifest deltas (per-case test-ID sets, old manifest → new manifest)

24 per-case manifests under `qualification/xsh/manifests/` (and the same bytes in
`campaign/cases/suites/`), re-frozen from the native macOS verification-profile build of the
new archive with `collect_manifests.py`. Total test IDs: **13106 → 13270**
(+164). **8** of 24 cases changed their ID set; 16 are
unchanged (same selector, same tests).

| case | old IDs | new IDs | delta | manifest sha256 (new) |
|---|---|---|---|---|
| `xsh.suite.crate.graviola-cpu.v1` | 2 | 2 | unchanged | `2c2994f1385e8049…` |
| `xsh.suite.crate.oxish-client.v1` | 129 | 129 | unchanged | `3033e1aa0500f981…` |
| `xsh.suite.crate.xsh-allocator.v1` | 46 | 46 | unchanged | `de0bcd8b796b48e2…` |
| `xsh.suite.crate.xsh-archive.v1` | 107 | 118 | +11 / −0 | `012f58b73241026a…` |
| `xsh.suite.crate.xsh-fs.v1` | 61 | 61 | unchanged | `a6b1a89754df07dd…` |
| `xsh.suite.crate.xsh-fuzz.v1` | 37 | 37 | unchanged | `16a9e29766217762…` |
| `xsh.suite.crate.xsh-net.v1` | 73 | 78 | +5 / −0 | `8d8b2fa27cb3cbaf…` |
| `xsh.suite.crate.xsh-registry.v1` | 29 | 29 | unchanged | `32cf35abbcebed3b…` |
| `xsh.suite.crate.xsh-root.v1` | 31 | 31 | unchanged | `bfd10f6c076c3b8f…` |
| `xsh.suite.crate.xsh.v1` | 3753 | 3795 | +47 / −5 | `509426ce847d48c2…` |
| `xsh.suite.crate.xshi.v1` | 360 | 360 | unchanged | `1debb4fca1adb262…` |
| `xsh.suite.crate.xsht.v1` | 644 | 656 | +12 / −0 | `efbe7f0e6aa175ff…` |
| `xsh.suite.rust.ambient_fs_policy.v1` | 2 | 2 | unchanged | `b829829e1990c9d8…` |
| `xsh.suite.rust.core_compat_boundaries.v1` | 14 | 14 | unchanged | `7289d78665477abf…` |
| `xsh.suite.rust.core_compat_extra.v1` | 42 | 44 | +2 / −0 | `59bb601ede881722…` |
| `xsh.suite.rust.fs_transfer.v1` | 85 | 85 | unchanged | `aecc51bc85aac912…` |
| `xsh.suite.rust.integration.v1` | 344 | 360 | +16 / −0 | `c3b7c58845ef9f05…` |
| `xsh.suite.rust.linux_priv.v1` | 0 | 0 | unchanged | `5fdb215f64818319…` |
| `xsh.suite.rust.symbol_plateau.v1` | 1 | 1 | unchanged | `d8b8f1f2a1ccd2cc…` |
| `xsh.suite.rust.xshi_cli.v1` | 16 | 16 | unchanged | `976b422bce6e8d0d…` |
| `xsh.suite.rust.xshi_parity.v1` | 377 | 377 | unchanged | `02276cbe7a3e67f1…` |
| `xsh.suite.scripts.spec.v1` | 79 | 79 | unchanged | `ac27bac3c2b734c1…` |
| `xsh.suite.scripts.stdlib.v1` | 1596 | 1659 | +63 / −0 | `7e09a9619caf2dda…` |
| `xsh.suite.scripts.top.v1` | 5278 | 5291 | +13 / −0 | `907f1e431c9e0c06…` |

### `xsh.suite.crate.xsh-archive.v1`

Manifest sha256 `012f58b73241026a98f2c547ed58afb638b020bef34cc71998c98c24b37572c5` (old
`d05dca7738542bd10669cf02e43d51e4ef2bb54a4959590a2672a9dc56e8bdbe`).

Added (11):

- `extract::a_link_is_replaced_when_the_kept_links_stay_inside`
- `extract::a_replaced_link_cannot_turn_a_kept_link_into_an_escape`
- `extract::an_extraction_that_stops_while_it_publishes_leaves_no_part_of_it`
- `extract::members_cannot_use_a_link_that_is_not_created_yet`
- `extract::no_link_exists_before_the_links_are_checked`
- `extract::old_files_survive_when_another_program_is_in_the_way`
- `xsh-archive::extract::tests::a_directory_that_came_in_the_meantime_is_not_removed`
- `xsh-archive::extract::tests::a_merge_that_stops_puts_everything_back_with_and_without_exchange`
- `xsh-archive::extract::tests::hard_links_go_back_though_each_rename_changes_all`
- `xsh-archive::extract::tests::long_links_are_followed_to_the_first_name_that_is_not_a_directory`
- `xsh-archive::extract::tests::what_was_replaced_is_kept_when_it_can_not_go_back`

### `xsh.suite.crate.xsh-net.v1`

Manifest sha256 `8d8b2fa27cb3cbafe860eed7b7b139454b94ae3a908c56bc13afc7d94ed66c7c` (old
`3ad77f46d8b0447f242e8e31a747a332d891a44207af62d0b5eeb0c286b30bd2`).

Added (5):

- `xsh-net::proxy::tests::a_proxy_url_is_read_as_curl_reads_it`
- `xsh-net::proxy::tests::an_abandoned_forward_closes_its_connection_and_leaves_no_task`
- `xsh-net::proxy::tests::an_unusable_proxy_fails_without_naming_its_value`
- `xsh-net::proxy::tests::each_scheme_reads_the_variables_curl_reads`
- `xsh-net::proxy::tests::loopback_and_listed_hosts_connect_directly`

### `xsh.suite.crate.xsh.v1`

Manifest sha256 `509426ce847d48c266b77f03f86f821782a4042d0f621615ecff0302c3286802` (old
`19b981f3785a24ec72dcd941ace084ad39a57312ae8df978cc3e3b9e974a0d50`).

Added (47):

- `xsh::modules::fs::tests::shared_map_u16_refuses_misaligned_out_of_range_value_and_orders`
- `xsh::modules::fs::tests::shared_map_u16_round_trips_across_mappings_and_orders`
- `xsh::modules::guest_memory::tests::a_mapping_stays_pinned_until_the_last_of_its_slots_ends`
- `xsh::modules::guest_memory::tests::a_registered_mapping_closes_only_after_its_slot_is_deleted`
- `xsh::modules::guest_memory::tests::a_slot_records_its_mapping_range_and_replacement_replaces_it`
- `xsh::modules::guest_memory::tests::closing_an_unregistered_mapping_is_unchanged`
- `xsh::modules::guest_memory::tests::closing_the_vm_descriptor_ends_every_slot_it_registered`
- `xsh::modules::guest_memory::tests::dropping_a_pinned_handle_defers_unmap_until_the_last_slot_ends`
- `xsh::modules::guest_memory::tests::dropping_an_unregistered_mapping_unmaps_it`
- `xsh::modules::guest_memory::tests::ids_are_never_reused`
- `xsh::modules::guest_memory::tests::replacing_a_slot_releases_the_mapping_it_named_before`
- `xsh::modules::guest_memory::tests::replacing_or_closing_a_slot_unmaps_a_deferred_mapping`
- `xsh::modules::patch::tests::a_concurrently_created_directory_is_accepted`
- `xsh::modules::patch::tests::a_concurrently_created_file_is_refused`
- `xsh::modules::patch::tests::a_concurrently_created_symlink_is_refused`
- `xsh::modules::regex::posix::tests::a_pattern_is_compiled_once_while_it_is_among_the_last_used`
- `xsh::prepared_cache::tests::a_same_size_replacement_does_not_reuse_the_memoized_digest`
- `xsh::prepared_cache::tests::executable_digest_is_memoized_by_the_executable_file_identity`
- `xsh::runtime::eval::a_sole_owner_writes_a_pinned_list_in_place_and_a_shared_one_copies`
- `xsh::runtime::eval::allocation_slot_spreads_page_aligned_addresses`
- `xsh::runtime::eval::indexed::full::consumer_defect_tests::a_path_literal_argument_fits_its_parameter_whether_or_not_the_result_is_read`
- `xsh::runtime::eval::indexed::full::consumer_defect_tests::a_plain_slot_fact_never_describes_a_handle`
- `xsh::runtime::eval::indexed::full::consumer_defect_tests::every_block_of_a_driver_step_keeps_its_locals`
- `xsh::runtime::eval::indexed::full::formal_bridge::raw_full::image_round_trip::write_forged_image_verdicts`
- `xsh::runtime::eval::indexed::full::hand_over::tests::bytes_with_parameter_fallback_hands_over_receiver`
- `xsh::runtime::eval::indexed::full::hand_over::tests::scanning_hand_overs_prepares_no_call_in_dead_code`
- `xsh::runtime::eval::indexed::full::program_image::dense_list_constants_refuse_a_foreign_width_or_short_presence_words`
- `xsh::runtime::eval::indexed::full::program_image::dense_list_constants_round_trip_through_the_prepared_constant_codec`
- `xsh::runtime::eval::indexed::full::structure::forgery_tests::dense_value_rows_relate_their_presence_words_to_the_element_count`
- `xsh::runtime::eval::indexed::full::tests::a_producer_context_no_proof_consults_is_refused`
- `xsh::runtime::eval::indexed::full::tests::checked_plans_outside_the_encoded_scope_reach_no_encoded_row`
- `xsh::runtime::eval::indexed::full::tests::dense_constant_image_values_decode_into_the_dense_buffer`
- `xsh::runtime::eval::indexed::full::tests::dense_image_values_refuse_a_foreign_width`
- `xsh::runtime::eval::indexed::full::tests::dense_image_values_refuse_a_short_presence_bitmap`
- `xsh::runtime::eval::indexed::full::tests::dense_lists_encode_as_tagged_dense_image_values`
- `xsh::runtime::eval::indexed::full::tests::generic_literal_record_capture_verifies_without_host_calls`
- `xsh::runtime::eval::indexed::full::tests::prepared_literal_list_constants_are_dense_at_the_threshold`
- `xsh::runtime::eval::indexed::full::tests::try_capture_authenticates_each_member_of_an_explicit_nominal_union`
- `xsh::runtime::eval::indexed::full::verify_schemes::body::tests::ordinary_generic_body_loops_preserve_owned_reachable_exits`
- `xsh::runtime::eval::indexed::full::verify_schemes::producers::declared_producer_fact_tests::explicit_capture_union_checks_every_nominal_member_and_bounds_work`
- `xsh::runtime::eval::interruption_checkpoint_tests::abandonment_precedes_due_deadline_at_the_checkpoint_span`
- `xsh::runtime::eval::interruption_checkpoint_tests::deadline_precedes_test_cancel_and_force_aborts_cleanup`
- `xsh::runtime::eval::interruption_checkpoint_tests::recorded_signal_retains_shutdown_status_and_allows_normal_cleanup`
- `xsh::runtime::eval::lowered_run::held_value_tests::a_constant_list_is_dense_at_the_threshold_regardless_of_length`
- `xsh::runtime::eval::lowered_run::record_binding_tests::an_accepted_list_stays_remembered_while_another_list_parameter_is_checked`
- `xsh::runtime::eval::lowered_run::record_binding_tests::lists_in_one_accepted_set_are_remembered_together`
- `xsh::runtime::process::tests::pending_signal_relay_skips_shared_signals_and_re_raises_thread_private_ones`

Removed (5):

- `xsh::runtime::eval::indexed::full::tests::dense_lists_encode_through_the_plain_list_image_alias`
- `xsh::runtime::eval::indexed::full::tests::generic_literal_record_capture_requires_producer_demand_without_host_calls`
- `xsh::runtime::eval::indexed::full::tests::generic_producer_absence_needs_no_instruction_parent_index`
- `xsh::runtime::eval::indexed::full::tests::generic_producer_demand_excludes_checked_plans_outside_the_encoded_scope`
- `xsh::runtime::eval::indexed::full::verify_schemes::body::tests::ordinary_generic_body_loops_preserve_owned_reachable_exits_without_producer_demand`

### `xsh.suite.crate.xsht.v1`

Manifest sha256 `efbe7f0e6aa175ff7245d030ec6f7fdd14512ff4ae64d5bbdd7b548bcf894e3a` (old
`fd019a96d2edd479e7116c498bb5788164ca927947bd7e25bea3b5d27ff4c487`).

Added (12):

- `xsht::xsht::cli::profile::native::tests::call_site_lines_count_newlines_before_the_offset`
- `xsht::xsht::cli::profile::native::tests::native_report_shape_matches_the_unified_format`
- `xsht::xsht::cli::profile::native::tests::receipt_phases_parse_from_the_last_line`
- `xsht::xsht::cli::profile::native::tests::sample_tokens_map_to_xsh_function_indices`
- `xsht::xsht::cli::profile::native::tests::timing_marks_are_deltas_between_consecutive_phases`
- `xsht::xsht::cli::profile::tests::compare_matches_a_sampling_site_to_an_attribution_site_by_location`
- `xsht::xsht::cli::surface::tests::every_emitted_api_id_exists_in_the_catalog`
- `xsht::xsht::cli::surface::tests::extracts_module_calls_methods_records_and_effects`
- `xsht::xsht::cli::surface::tests::records_specialized_module_factories`
- `xsht::xsht::cli::surface::tests::rejects_a_root_that_is_not_a_directory`
- `xsht::xsht::cli::surface::tests::reports_parse_and_check_errors_and_still_exits_zero`
- `xsht::xsht::cli::surface::tests::resolves_imports_deps_and_sorted_root_discovery`

### `xsh.suite.rust.core_compat_extra.v1`

Manifest sha256 `59bb601ede881722ee7285e937e7585ce7dbd6049042858d2b85b3ae0488618d` (old
`4a04358a1ed68fe271cbb4889564cb59426b1c465fa3acf334075f0d9dfcfd9b`).

Added (2):

- `core_compat_extra::pty::read_secret_disables_echo_before_prompt_and_restores_it`
- `core_compat_extra::pty::read_secret_preserves_piped_input`

### `xsh.suite.rust.integration.v1`

Manifest sha256 `c3b7c58845ef9f05d1e48ee51fd14fc0993101fe18848161804a7704d3dcb0f7` (old
`05d356be6827e63c1ae6fb2a8a5be5f1504e66f36551480eaf0b7fe0a7d078b9`).

Added (16):

- `integration::runtime::collections::byte_writes_through_a_helper_proc_allocate_within_a_constant_of_an_empty_loop`
- `integration::runtime::collections::enum_value_expressions_stay_on_the_immediate_driver`
- `integration::runtime::collections::for_index_loops_allocate_within_a_constant_of_plain_loops`
- `integration::runtime::collections::lazy_boolean_expressions_stay_on_the_in_place_driver`
- `integration::runtime::collections::shared_list_nested_writes_cost_the_same_at_any_list_size`
- `integration::runtime::prepared_cache::prepared_cache_concurrent_first_hits_publish_one_valid_promotion`
- `integration::runtime::prepared_cache::prepared_cache_derives_a_missing_proof_again`
- `integration::runtime::prepared_cache::prepared_cache_evicts_a_proof_with_its_image_and_counts_both`
- `integration::runtime::prepared_cache::prepared_cache_holds_a_proof_that_outlived_its_image_to_the_next_image`
- `integration::runtime::prepared_cache::prepared_cache_never_trusts_a_proof_beside_an_image_it_is_not_of`
- `integration::runtime::prepared_cache::prepared_cache_promotes_an_entry_image_on_its_first_hit_and_trusts_it_after`
- `integration::runtime::prepared_cache::prepared_cache_refuses_damaged_promoted_entries_and_proofs_bound_elsewhere`
- `integration::runtime::prepared_cache::prepared_cache_refuses_the_proof_file_of_another_entry`
- `integration::runtime::prepared_cache::prepared_cache_refuses_writable_and_linked_proofs`
- `integration::runtime::prepared_cache::prepared_cache_reports_a_promotion_it_could_not_store`
- `integration::runtime::prepared_cache::prepared_cache_trusted_and_forced_full_hits_match_uncached_runs_under_the_oracle`

### `xsh.suite.scripts.stdlib.v1`

Manifest sha256 `7e09a9619caf2dda36730360a6c5417025e8772ed60dbf749459053d1f1132b9` (old
`adc38a07dbf42d5860f059e37e4b5de810361d18526f0078797810eeadaa6c7a`).

Added (63):

- `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_aes128_gcm_matches_nist_vectors`
- `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_chacha20poly1305_matches_rfc8439`
- `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_hkdf_sha256_matches_rfc5869`
- `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_p256_ecdsa_signs_and_verifies`
- `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_p256_public_and_ecdh_match_rfc_vectors`
- `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_p256_rejects_malformed_inputs`
- `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_rsa_verify_pkcs1_sha256`
- `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_x25519_matches_rfc7748`
- `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_xchacha20poly1305_round_trips`
- `tests/xsh/stdlib/crypto.xsh::test_crypto_ed25519_sign_rejects_malformed_seeds`
- `tests/xsh/stdlib/crypto.xsh::test_crypto_ed25519_signs_rfc8032_vectors`
- `tests/xsh/stdlib/fs.xsh::test_fs_shared_map_u16_atomic_operations`
- `tests/xsh/stdlib/html.xsh::html_builds_the_tree_a_browser_builds`
- `tests/xsh/stdlib/html.xsh::html_decodes_and_escapes_references`
- `tests/xsh/stdlib/html.xsh::html_describes_each_node`
- `tests/xsh/stdlib/html.xsh::html_parses_a_fragment_in_its_context`
- `tests/xsh/stdlib/html.xsh::html_places_what_belongs_outside_the_body`
- `tests/xsh/stdlib/html.xsh::html_survives_deep_markup`
- `tests/xsh/stdlib/linux_device_ioctl.xsh::test_kvm_queries_require_exact_integer_widths`
- `tests/xsh/stdlib/linux_kvm.xsh::test_a_failed_start_after_the_first_slot_can_start_again`
- `tests/xsh/stdlib/linux_kvm.xsh::test_a_guest_does_port_io_and_is_stopped_inside_a_loop`
- `tests/xsh/stdlib/linux_kvm.xsh::test_a_new_mapping_finishes_the_exit_of_the_old_one`
- `tests/xsh/stdlib/linux_kvm.xsh::test_a_refused_register_fails_the_whole_request`
- `tests/xsh/stdlib/linux_kvm.xsh::test_a_reply_survives_a_run_that_is_stopped_at_once`
- `tests/xsh/stdlib/linux_kvm.xsh::test_a_script_cannot_keep_the_vcpu_from_running`
- `tests/xsh/stdlib/linux_kvm.xsh::test_a_script_cannot_make_the_runtime_wait_for_an_exit`
- `tests/xsh/stdlib/linux_kvm.xsh::test_a_seccomp_filter_refuses_a_call_and_must_be_valid`
- `tests/xsh/stdlib/linux_kvm.xsh::test_a_vcpu_does_not_depend_on_its_descriptor_number`
- `tests/xsh/stdlib/linux_kvm.xsh::test_an_exit_that_is_not_taken_survives_a_stop_and_a_run`
- `tests/xsh/stdlib/linux_kvm.xsh::test_closing_the_vm_releases_its_mappings_for_close`
- `tests/xsh/stdlib/linux_kvm.xsh::test_deleting_a_slot_releases_its_mapping_for_close`
- `tests/xsh/stdlib/linux_kvm.xsh::test_memory_slots_check_their_range_and_keep_their_pages`
- `tests/xsh/stdlib/linux_kvm.xsh::test_no_request_waits_for_a_running_vcpu`
- `tests/xsh/stdlib/linux_kvm.xsh::test_only_the_run_page_of_a_vcpu_is_run`
- `tests/xsh/stdlib/linux_kvm.xsh::test_replacing_a_slot_moves_the_pin_to_the_new_mapping`
- `tests/xsh/stdlib/net_proxy.xsh::test_a_callers_headers_reach_only_their_reader`
- `tests/xsh/stdlib/net_proxy.xsh::test_a_proxy_password_is_never_printed`
- `tests/xsh/stdlib/net_proxy.xsh::test_a_proxy_that_dies_midway_fails_the_request`
- `tests/xsh/stdlib/net_proxy.xsh::test_a_redirect_leaves_the_proxy_credentials_behind`
- `tests/xsh/stdlib/net_proxy.xsh::test_a_refused_tunnel_fails_without_the_password`
- `tests/xsh/stdlib/net_proxy.xsh::test_a_silent_proxy_is_bounded_by_connect_timeout`
- `tests/xsh/stdlib/net_proxy.xsh::test_a_tunnel_does_not_weaken_certificate_checks`
- `tests/xsh/stdlib/net_proxy.xsh::test_an_abandoned_forward_closes_its_connection`
- `tests/xsh/stdlib/net_proxy.xsh::test_an_unreachable_proxy_fails_the_request`
- `tests/xsh/stdlib/net_proxy.xsh::test_http2_negotiates_through_a_tunnel`
- `tests/xsh/stdlib/net_proxy.xsh::test_https_uses_a_tunnel_and_keeps_its_connection`
- `tests/xsh/stdlib/net_proxy.xsh::test_loopback_and_no_proxy_hosts_connect_directly`
- `tests/xsh/stdlib/net_proxy.xsh::test_plain_http_is_forwarded_whole`
- `tests/xsh/stdlib/net_proxy.xsh::test_two_proxy_settings_never_share_a_connection`
- `tests/xsh/stdlib/net_sockets.xsh::test_wait_any_fails_when_another_worker_closes_a_listener`
- `tests/xsh/stdlib/net_sockets.xsh::test_wait_any_goes_on_with_tls_records_send_some_left_queued`
- `tests/xsh/stdlib/net_sockets.xsh::test_wait_any_is_ended_by_a_deadline`
- `tests/xsh/stdlib/net_sockets.xsh::test_wait_any_refuses_sockets_and_files_it_cannot_wait_on`
- `tests/xsh/stdlib/net_sockets.xsh::test_wait_any_reports_ready_udp_connections_listeners_and_files`
- `tests/xsh/stdlib/net_sockets.xsh::test_wait_any_sees_bytes_a_tls_session_already_holds`
- `tests/xsh/stdlib/net_sockets.xsh::test_wait_any_waits_for_the_first_event_or_its_timeout`
- `tests/xsh/stdlib/net_url.xsh::test_parse_url_decodes_query_pairs_in_order`
- `tests/xsh/stdlib/net_url.xsh::test_parse_url_reads_hosts_as_browsers_do`
- `tests/xsh/stdlib/net_url.xsh::test_parse_url_refuses_malformed_addresses_without_repeating_them`
- `tests/xsh/stdlib/net_url.xsh::test_parse_url_reports_absent_parts_as_null`
- `tests/xsh/stdlib/net_url.xsh::test_parse_url_resolves_a_reference`
- `tests/xsh/stdlib/net_url.xsh::test_parse_url_splits_and_normalizes_an_address`
- `tests/xsh/stdlib/regex.xsh::test_regex_bytes_capture_finds_the_leftmost_match`

### `xsh.suite.scripts.top.v1`

Manifest sha256 `907f1e431c9e0c06991b8094ad9044595c3ce2ba18849fe577b295244c449394` (old
`19ec02bcd8a1cafde3f873c46a4be6ab49fd7492ea409e266cd3c3353b6aba73`).

Added (13):

- `tests/xsh/complexity-regression.xsh::test_complexity_suite_scales_with_the_work_not_the_collection`
- `tests/xsh/coverage-decisions.xsh::test_coverage_keeps_lazy_boolean_reports_equal_on_both_routes`
- `tests/xsh/dense-list-values.xsh::test_dense_list_all_null_fits_optional_heap_items`
- `tests/xsh/enum-value-expressions.xsh::test_enum_payload_values_survive_bindings_and_collections`
- `tests/xsh/enum-value-expressions.xsh::test_enum_values_from_expressions_keep_their_variant`
- `tests/xsh/enum-value-expressions.xsh::test_enum_values_match_the_same_in_statements_and_expressions`
- `tests/xsh/lazy-boolean-expressions.xsh::test_lazy_boolean_values_decide_both_sides`
- `tests/xsh/lazy-boolean-expressions.xsh::test_lazy_boolean_values_short_circuit`
- `tests/xsh/lint-enum-test-chain.xsh::test_enum_test_chain_accepts_tests_of_different_values`
- `tests/xsh/lint-enum-test-chain.xsh::test_enum_test_chain_reports_repeated_pattern_tests`
- `tests/xsh/profile-compare.xsh::test_profile_compare_matches_a_qualified_sampling_site_by_location`
- `tests/xsh/try-capture.xsh::test_try_explicit_nominal_union_preserves_return_local_and_cleanup_errors`
- `tests/xsh/try-capture.xsh::test_try_explicit_nominal_union_rejects_uncovered_sources`

## Oracle comparison (old cbfcff17 receipts vs new receipts)

Old receipts: `campaign/cases/oracle/archive/cbfcff17/<case>.json` (recorded on the old
epoch with the old revision). New receipts: `campaign/cases/oracle/<case>.json` (new epoch,
new revision).

| case | old per-test counts | new per-test counts | ID set | outcome changes on shared IDs |
|---|---|---|---|---|
| `build.xsh_release.v1` | exit=0 stdout `6a39b667df3b…` | exit=0 stdout `6a39b667df3b…` | n/a | none |
| `cli.xsh.concurrency.v1` | stdout `25d3387639f7…` | stdout `25d3387639f7…` | n/a | none |
| `cli.xsh.fs_workload.v1` | stdout `6a39b667df3b…` | stdout `6a39b667df3b…` | n/a | none |
| `cli.xsh.network.v1` | stdout `5348f3c68783…` | stdout `5348f3c68783…` | n/a | none |
| `cli.xsh.prebuilt_smoke.v1` | stdout `81abdbaf1dbf…` | stdout `81abdbaf1dbf…` | n/a | none |
| `cli.xsh.subprocess.v1` | stdout `df87b5424859…` | stdout `df87b5424859…` | n/a | none |
| `xsh.release.native_hardware.v1` | pass_release artifact `cb7e6f9a9b88…` | pass_release artifact `a29bebb59a5a…` | n/a | see below |
| `xsh.release.parity.v1` | pass_release artifact `cb7e6f9a9b88…` | pass_release artifact `a29bebb59a5a…` | n/a | see below |
| `xsh.release.pipeline.v1` | pass_release artifact `None…` | pass_release artifact `None…` | n/a | see below |
| `xsh.suite.crate.graviola-cpu.v1` | passed=2 | passed=2 | same | 0 |
| `xsh.suite.crate.oxish-client.v1` | passed=124, skipped=5 | passed=124, skipped=5 | same | 0 |
| `xsh.suite.crate.xsh-allocator.v1` | passed=46 | passed=46 | same | 0 |
| `xsh.suite.crate.xsh-archive.v1` | passed=107 | passed=118 | +11 / −0 | 0 |
| `xsh.suite.crate.xsh-fs.v1` | passed=61 | passed=61 | same | 0 |
| `xsh.suite.crate.xsh-fuzz.v1` | failed=1, passed=36 | failed=1, passed=36 | same | 0 |
| `xsh.suite.crate.xsh-net.v1` | passed=73 | passed=78 | +5 / −0 | 0 |
| `xsh.suite.crate.xsh-registry.v1` | passed=29 | passed=29 | same | 0 |
| `xsh.suite.crate.xsh-root.v1` | passed=31 | passed=31 | same | 0 |
| `xsh.suite.crate.xsh.v1` | passed=3738, skipped=15 | passed=3778, skipped=17 | +47 / −5 | 0 |
| `xsh.suite.crate.xshi.v1` | passed=360 | passed=360 | same | 0 |
| `xsh.suite.crate.xsht.v1` | passed=641, skipped=3 | passed=653, skipped=3 | +12 / −0 | 0 |
| `xsh.suite.rust.ambient_fs_policy.v1` | passed=2 | passed=2 | same | 0 |
| `xsh.suite.rust.core_compat_boundaries.v1` | passed=14 | passed=14 | same | 0 |
| `xsh.suite.rust.core_compat_extra.v1` | passed=40, skipped=2 | passed=42, skipped=2 | +2 / −0 | 0 |
| `xsh.suite.rust.fs_transfer.v1` | passed=85 | passed=85 | same | 0 |
| `xsh.suite.rust.integration.v1` | passed=342, skipped=2 | passed=358, skipped=2 | +16 / −0 | 0 |
| `xsh.suite.rust.linux_priv.v1` | — | — | same | 0 |
| `xsh.suite.rust.symbol_plateau.v1` | passed=1 | passed=1 | same | 0 |
| `xsh.suite.rust.xshi_cli.v1` | passed=16 | passed=16 | same | 0 |
| `xsh.suite.rust.xshi_parity.v1` | failed=1, passed=376 | passed=377 | same | 1 |
| `xsh.suite.scripts.spec.v1` | passed=79 | passed=79 | same | 0 |
| `xsh.suite.scripts.stdlib.v1` | failed=1, passed=1381, skipped=214 | passed=1428, skipped=231 | +63 / −0 | 1 |
| `xsh.suite.scripts.top.v1` | passed=5218, skipped=58, timed_out=2 | passed=5233, skipped=58 | +13 / −0 | 2 |

Outcome changes on shared test IDs (old epoch/old revision → new epoch/new revision):

### `xsh.suite.crate.xsh-archive.v1`

- New IDs (11) and their new outcome:
  - `extract::a_link_is_replaced_when_the_kept_links_stay_inside`: `passed`
  - `extract::a_replaced_link_cannot_turn_a_kept_link_into_an_escape`: `passed`
  - `extract::an_extraction_that_stops_while_it_publishes_leaves_no_part_of_it`: `passed`
  - `extract::members_cannot_use_a_link_that_is_not_created_yet`: `passed`
  - `extract::no_link_exists_before_the_links_are_checked`: `passed`
  - `extract::old_files_survive_when_another_program_is_in_the_way`: `passed`
  - `xsh-archive::extract::tests::a_directory_that_came_in_the_meantime_is_not_removed`: `passed`
  - `xsh-archive::extract::tests::a_merge_that_stops_puts_everything_back_with_and_without_exchange`: `passed`
  - `xsh-archive::extract::tests::hard_links_go_back_though_each_rename_changes_all`: `passed`
  - `xsh-archive::extract::tests::long_links_are_followed_to_the_first_name_that_is_not_a_directory`: `passed`
  - `xsh-archive::extract::tests::what_was_replaced_is_kept_when_it_can_not_go_back`: `passed`

### `xsh.suite.crate.xsh-net.v1`

- New IDs (5) and their new outcome:
  - `xsh-net::proxy::tests::a_proxy_url_is_read_as_curl_reads_it`: `passed`
  - `xsh-net::proxy::tests::an_abandoned_forward_closes_its_connection_and_leaves_no_task`: `passed`
  - `xsh-net::proxy::tests::an_unusable_proxy_fails_without_naming_its_value`: `passed`
  - `xsh-net::proxy::tests::each_scheme_reads_the_variables_curl_reads`: `passed`
  - `xsh-net::proxy::tests::loopback_and_listed_hosts_connect_directly`: `passed`

### `xsh.suite.crate.xsh.v1`

- New IDs (47) and their new outcome:
  - `xsh::modules::fs::tests::shared_map_u16_refuses_misaligned_out_of_range_value_and_orders`: `passed`
  - `xsh::modules::fs::tests::shared_map_u16_round_trips_across_mappings_and_orders`: `passed`
  - `xsh::modules::guest_memory::tests::a_mapping_stays_pinned_until_the_last_of_its_slots_ends`: `passed`
  - `xsh::modules::guest_memory::tests::a_registered_mapping_closes_only_after_its_slot_is_deleted`: `passed`
  - `xsh::modules::guest_memory::tests::a_slot_records_its_mapping_range_and_replacement_replaces_it`: `passed`
  - `xsh::modules::guest_memory::tests::closing_an_unregistered_mapping_is_unchanged`: `passed`
  - `xsh::modules::guest_memory::tests::closing_the_vm_descriptor_ends_every_slot_it_registered`: `passed`
  - `xsh::modules::guest_memory::tests::dropping_a_pinned_handle_defers_unmap_until_the_last_slot_ends`: `passed`
  - `xsh::modules::guest_memory::tests::dropping_an_unregistered_mapping_unmaps_it`: `passed`
  - `xsh::modules::guest_memory::tests::ids_are_never_reused`: `passed`
  - `xsh::modules::guest_memory::tests::replacing_a_slot_releases_the_mapping_it_named_before`: `passed`
  - `xsh::modules::guest_memory::tests::replacing_or_closing_a_slot_unmaps_a_deferred_mapping`: `passed`
  - `xsh::modules::patch::tests::a_concurrently_created_directory_is_accepted`: `passed`
  - `xsh::modules::patch::tests::a_concurrently_created_file_is_refused`: `passed`
  - `xsh::modules::patch::tests::a_concurrently_created_symlink_is_refused`: `passed`
  - `xsh::modules::regex::posix::tests::a_pattern_is_compiled_once_while_it_is_among_the_last_used`: `passed`
  - `xsh::prepared_cache::tests::a_same_size_replacement_does_not_reuse_the_memoized_digest`: `passed`
  - `xsh::prepared_cache::tests::executable_digest_is_memoized_by_the_executable_file_identity`: `passed`
  - `xsh::runtime::eval::a_sole_owner_writes_a_pinned_list_in_place_and_a_shared_one_copies`: `passed`
  - `xsh::runtime::eval::allocation_slot_spreads_page_aligned_addresses`: `passed`
  - `xsh::runtime::eval::indexed::full::consumer_defect_tests::a_path_literal_argument_fits_its_parameter_whether_or_not_the_result_is_read`: `passed`
  - `xsh::runtime::eval::indexed::full::consumer_defect_tests::a_plain_slot_fact_never_describes_a_handle`: `skipped`
  - `xsh::runtime::eval::indexed::full::consumer_defect_tests::every_block_of_a_driver_step_keeps_its_locals`: `passed`
  - `xsh::runtime::eval::indexed::full::formal_bridge::raw_full::image_round_trip::write_forged_image_verdicts`: `skipped`
  - `xsh::runtime::eval::indexed::full::hand_over::tests::bytes_with_parameter_fallback_hands_over_receiver`: `passed`
  - `xsh::runtime::eval::indexed::full::hand_over::tests::scanning_hand_overs_prepares_no_call_in_dead_code`: `passed`
  - `xsh::runtime::eval::indexed::full::program_image::dense_list_constants_refuse_a_foreign_width_or_short_presence_words`: `passed`
  - `xsh::runtime::eval::indexed::full::program_image::dense_list_constants_round_trip_through_the_prepared_constant_codec`: `passed`
  - `xsh::runtime::eval::indexed::full::structure::forgery_tests::dense_value_rows_relate_their_presence_words_to_the_element_count`: `passed`
  - `xsh::runtime::eval::indexed::full::tests::a_producer_context_no_proof_consults_is_refused`: `passed`
  - `xsh::runtime::eval::indexed::full::tests::checked_plans_outside_the_encoded_scope_reach_no_encoded_row`: `passed`
  - `xsh::runtime::eval::indexed::full::tests::dense_constant_image_values_decode_into_the_dense_buffer`: `passed`
  - `xsh::runtime::eval::indexed::full::tests::dense_image_values_refuse_a_foreign_width`: `passed`
  - `xsh::runtime::eval::indexed::full::tests::dense_image_values_refuse_a_short_presence_bitmap`: `passed`
  - `xsh::runtime::eval::indexed::full::tests::dense_lists_encode_as_tagged_dense_image_values`: `passed`
  - `xsh::runtime::eval::indexed::full::tests::generic_literal_record_capture_verifies_without_host_calls`: `passed`
  - `xsh::runtime::eval::indexed::full::tests::prepared_literal_list_constants_are_dense_at_the_threshold`: `passed`
  - `xsh::runtime::eval::indexed::full::tests::try_capture_authenticates_each_member_of_an_explicit_nominal_union`: `passed`
  - `xsh::runtime::eval::indexed::full::verify_schemes::body::tests::ordinary_generic_body_loops_preserve_owned_reachable_exits`: `passed`
  - `xsh::runtime::eval::indexed::full::verify_schemes::producers::declared_producer_fact_tests::explicit_capture_union_checks_every_nominal_member_and_bounds_work`: `passed`
  - `xsh::runtime::eval::interruption_checkpoint_tests::abandonment_precedes_due_deadline_at_the_checkpoint_span`: `passed`
  - `xsh::runtime::eval::interruption_checkpoint_tests::deadline_precedes_test_cancel_and_force_aborts_cleanup`: `passed`
  - `xsh::runtime::eval::interruption_checkpoint_tests::recorded_signal_retains_shutdown_status_and_allows_normal_cleanup`: `passed`
  - `xsh::runtime::eval::lowered_run::held_value_tests::a_constant_list_is_dense_at_the_threshold_regardless_of_length`: `passed`
  - `xsh::runtime::eval::lowered_run::record_binding_tests::an_accepted_list_stays_remembered_while_another_list_parameter_is_checked`: `passed`
  - `xsh::runtime::eval::lowered_run::record_binding_tests::lists_in_one_accepted_set_are_remembered_together`: `passed`
  - `xsh::runtime::process::tests::pending_signal_relay_skips_shared_signals_and_re_raises_thread_private_ones`: `passed`
- Removed IDs (5):
  - `xsh::runtime::eval::indexed::full::tests::dense_lists_encode_through_the_plain_list_image_alias`: old outcome `passed`
  - `xsh::runtime::eval::indexed::full::tests::generic_literal_record_capture_requires_producer_demand_without_host_calls`: old outcome `passed`
  - `xsh::runtime::eval::indexed::full::tests::generic_producer_absence_needs_no_instruction_parent_index`: old outcome `passed`
  - `xsh::runtime::eval::indexed::full::tests::generic_producer_demand_excludes_checked_plans_outside_the_encoded_scope`: old outcome `passed`
  - `xsh::runtime::eval::indexed::full::verify_schemes::body::tests::ordinary_generic_body_loops_preserve_owned_reachable_exits_without_producer_demand`: old outcome `passed`

### `xsh.suite.crate.xsht.v1`

- New IDs (12) and their new outcome:
  - `xsht::xsht::cli::profile::native::tests::call_site_lines_count_newlines_before_the_offset`: `passed`
  - `xsht::xsht::cli::profile::native::tests::native_report_shape_matches_the_unified_format`: `passed`
  - `xsht::xsht::cli::profile::native::tests::receipt_phases_parse_from_the_last_line`: `passed`
  - `xsht::xsht::cli::profile::native::tests::sample_tokens_map_to_xsh_function_indices`: `passed`
  - `xsht::xsht::cli::profile::native::tests::timing_marks_are_deltas_between_consecutive_phases`: `passed`
  - `xsht::xsht::cli::profile::tests::compare_matches_a_sampling_site_to_an_attribution_site_by_location`: `passed`
  - `xsht::xsht::cli::surface::tests::every_emitted_api_id_exists_in_the_catalog`: `passed`
  - `xsht::xsht::cli::surface::tests::extracts_module_calls_methods_records_and_effects`: `passed`
  - `xsht::xsht::cli::surface::tests::records_specialized_module_factories`: `passed`
  - `xsht::xsht::cli::surface::tests::rejects_a_root_that_is_not_a_directory`: `passed`
  - `xsht::xsht::cli::surface::tests::reports_parse_and_check_errors_and_still_exits_zero`: `passed`
  - `xsht::xsht::cli::surface::tests::resolves_imports_deps_and_sorted_root_discovery`: `passed`

### `xsh.suite.rust.core_compat_extra.v1`

- New IDs (2) and their new outcome:
  - `core_compat_extra::pty::read_secret_disables_echo_before_prompt_and_restores_it`: `passed`
  - `core_compat_extra::pty::read_secret_preserves_piped_input`: `passed`

### `xsh.suite.rust.integration.v1`

- New IDs (16) and their new outcome:
  - `integration::runtime::collections::byte_writes_through_a_helper_proc_allocate_within_a_constant_of_an_empty_loop`: `passed`
  - `integration::runtime::collections::enum_value_expressions_stay_on_the_immediate_driver`: `passed`
  - `integration::runtime::collections::for_index_loops_allocate_within_a_constant_of_plain_loops`: `passed`
  - `integration::runtime::collections::lazy_boolean_expressions_stay_on_the_in_place_driver`: `passed`
  - `integration::runtime::collections::shared_list_nested_writes_cost_the_same_at_any_list_size`: `passed`
  - `integration::runtime::prepared_cache::prepared_cache_concurrent_first_hits_publish_one_valid_promotion`: `passed`
  - `integration::runtime::prepared_cache::prepared_cache_derives_a_missing_proof_again`: `passed`
  - `integration::runtime::prepared_cache::prepared_cache_evicts_a_proof_with_its_image_and_counts_both`: `passed`
  - `integration::runtime::prepared_cache::prepared_cache_holds_a_proof_that_outlived_its_image_to_the_next_image`: `passed`
  - `integration::runtime::prepared_cache::prepared_cache_never_trusts_a_proof_beside_an_image_it_is_not_of`: `passed`
  - `integration::runtime::prepared_cache::prepared_cache_promotes_an_entry_image_on_its_first_hit_and_trusts_it_after`: `passed`
  - `integration::runtime::prepared_cache::prepared_cache_refuses_damaged_promoted_entries_and_proofs_bound_elsewhere`: `passed`
  - `integration::runtime::prepared_cache::prepared_cache_refuses_the_proof_file_of_another_entry`: `passed`
  - `integration::runtime::prepared_cache::prepared_cache_refuses_writable_and_linked_proofs`: `passed`
  - `integration::runtime::prepared_cache::prepared_cache_reports_a_promotion_it_could_not_store`: `passed`
  - `integration::runtime::prepared_cache::prepared_cache_trusted_and_forced_full_hits_match_uncached_runs_under_the_oracle`: `passed`

### `xsh.suite.rust.xshi_parity.v1`

- Outcome changes on shared IDs (1):
  - `xshi_parity::fs::native_fs_ctrl_z_is_ignored_during_copy_and_external_job_control_still_works`: `failed` → `passed`

### `xsh.suite.scripts.stdlib.v1`

- Outcome changes on shared IDs (1):
  - `tests/xsh/stdlib/unix.xsh::test_unix_process_group_can_be_signaled_without_killing_its_parent`: `failed` → `passed`
- New IDs (63) and their new outcome:
  - `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_aes128_gcm_matches_nist_vectors`: `passed`
  - `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_chacha20poly1305_matches_rfc8439`: `passed`
  - `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_hkdf_sha256_matches_rfc5869`: `passed`
  - `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_p256_ecdsa_signs_and_verifies`: `passed`
  - `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_p256_public_and_ecdh_match_rfc_vectors`: `passed`
  - `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_p256_rejects_malformed_inputs`: `passed`
  - `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_rsa_verify_pkcs1_sha256`: `passed`
  - `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_x25519_matches_rfc7748`: `passed`
  - `tests/xsh/stdlib/crypto-graviola.xsh::test_crypto_xchacha20poly1305_round_trips`: `passed`
  - `tests/xsh/stdlib/crypto.xsh::test_crypto_ed25519_sign_rejects_malformed_seeds`: `passed`
  - `tests/xsh/stdlib/crypto.xsh::test_crypto_ed25519_signs_rfc8032_vectors`: `passed`
  - `tests/xsh/stdlib/fs.xsh::test_fs_shared_map_u16_atomic_operations`: `passed`
  - `tests/xsh/stdlib/html.xsh::html_builds_the_tree_a_browser_builds`: `passed`
  - `tests/xsh/stdlib/html.xsh::html_decodes_and_escapes_references`: `passed`
  - `tests/xsh/stdlib/html.xsh::html_describes_each_node`: `passed`
  - `tests/xsh/stdlib/html.xsh::html_parses_a_fragment_in_its_context`: `passed`
  - `tests/xsh/stdlib/html.xsh::html_places_what_belongs_outside_the_body`: `passed`
  - `tests/xsh/stdlib/html.xsh::html_survives_deep_markup`: `passed`
  - `tests/xsh/stdlib/linux_device_ioctl.xsh::test_kvm_queries_require_exact_integer_widths`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_a_failed_start_after_the_first_slot_can_start_again`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_a_guest_does_port_io_and_is_stopped_inside_a_loop`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_a_new_mapping_finishes_the_exit_of_the_old_one`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_a_refused_register_fails_the_whole_request`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_a_reply_survives_a_run_that_is_stopped_at_once`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_a_script_cannot_keep_the_vcpu_from_running`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_a_script_cannot_make_the_runtime_wait_for_an_exit`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_a_seccomp_filter_refuses_a_call_and_must_be_valid`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_a_vcpu_does_not_depend_on_its_descriptor_number`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_an_exit_that_is_not_taken_survives_a_stop_and_a_run`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_closing_the_vm_releases_its_mappings_for_close`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_deleting_a_slot_releases_its_mapping_for_close`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_memory_slots_check_their_range_and_keep_their_pages`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_no_request_waits_for_a_running_vcpu`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_only_the_run_page_of_a_vcpu_is_run`: `skipped`
  - `tests/xsh/stdlib/linux_kvm.xsh::test_replacing_a_slot_moves_the_pin_to_the_new_mapping`: `skipped`
  - `tests/xsh/stdlib/net_proxy.xsh::test_a_callers_headers_reach_only_their_reader`: `passed`
  - `tests/xsh/stdlib/net_proxy.xsh::test_a_proxy_password_is_never_printed`: `passed`
  - `tests/xsh/stdlib/net_proxy.xsh::test_a_proxy_that_dies_midway_fails_the_request`: `passed`
  - `tests/xsh/stdlib/net_proxy.xsh::test_a_redirect_leaves_the_proxy_credentials_behind`: `passed`
  - `tests/xsh/stdlib/net_proxy.xsh::test_a_refused_tunnel_fails_without_the_password`: `passed`
  - `tests/xsh/stdlib/net_proxy.xsh::test_a_silent_proxy_is_bounded_by_connect_timeout`: `passed`
  - `tests/xsh/stdlib/net_proxy.xsh::test_a_tunnel_does_not_weaken_certificate_checks`: `passed`
  - `tests/xsh/stdlib/net_proxy.xsh::test_an_abandoned_forward_closes_its_connection`: `passed`
  - `tests/xsh/stdlib/net_proxy.xsh::test_an_unreachable_proxy_fails_the_request`: `passed`
  - `tests/xsh/stdlib/net_proxy.xsh::test_http2_negotiates_through_a_tunnel`: `passed`
  - `tests/xsh/stdlib/net_proxy.xsh::test_https_uses_a_tunnel_and_keeps_its_connection`: `passed`
  - `tests/xsh/stdlib/net_proxy.xsh::test_loopback_and_no_proxy_hosts_connect_directly`: `passed`
  - `tests/xsh/stdlib/net_proxy.xsh::test_plain_http_is_forwarded_whole`: `passed`
  - `tests/xsh/stdlib/net_proxy.xsh::test_two_proxy_settings_never_share_a_connection`: `passed`
  - `tests/xsh/stdlib/net_sockets.xsh::test_wait_any_fails_when_another_worker_closes_a_listener`: `passed`
  - `tests/xsh/stdlib/net_sockets.xsh::test_wait_any_goes_on_with_tls_records_send_some_left_queued`: `passed`
  - `tests/xsh/stdlib/net_sockets.xsh::test_wait_any_is_ended_by_a_deadline`: `passed`
  - `tests/xsh/stdlib/net_sockets.xsh::test_wait_any_refuses_sockets_and_files_it_cannot_wait_on`: `passed`
  - `tests/xsh/stdlib/net_sockets.xsh::test_wait_any_reports_ready_udp_connections_listeners_and_files`: `passed`
  - `tests/xsh/stdlib/net_sockets.xsh::test_wait_any_sees_bytes_a_tls_session_already_holds`: `passed`
  - `tests/xsh/stdlib/net_sockets.xsh::test_wait_any_waits_for_the_first_event_or_its_timeout`: `passed`
  - `tests/xsh/stdlib/net_url.xsh::test_parse_url_decodes_query_pairs_in_order`: `passed`
  - `tests/xsh/stdlib/net_url.xsh::test_parse_url_reads_hosts_as_browsers_do`: `passed`
  - `tests/xsh/stdlib/net_url.xsh::test_parse_url_refuses_malformed_addresses_without_repeating_them`: `passed`
  - `tests/xsh/stdlib/net_url.xsh::test_parse_url_reports_absent_parts_as_null`: `passed`
  - `tests/xsh/stdlib/net_url.xsh::test_parse_url_resolves_a_reference`: `passed`
  - `tests/xsh/stdlib/net_url.xsh::test_parse_url_splits_and_normalizes_an_address`: `passed`
  - `tests/xsh/stdlib/regex.xsh::test_regex_bytes_capture_finds_the_leftmost_match`: `passed`

### `xsh.suite.scripts.top.v1`

- Outcome changes on shared IDs (2):
  - `tests/xsh/tooling-test.xsh::test_runner_cov_json_out_writes_structured_report`: `timed_out` → `passed`
  - `tests/xsh/tooling-test.xsh::test_runner_cov_preserves_json_and_write_failure_with_text_report`: `timed_out` → `passed`
- New IDs (13) and their new outcome:
  - `tests/xsh/complexity-regression.xsh::test_complexity_suite_scales_with_the_work_not_the_collection`: `passed`
  - `tests/xsh/coverage-decisions.xsh::test_coverage_keeps_lazy_boolean_reports_equal_on_both_routes`: `passed`
  - `tests/xsh/dense-list-values.xsh::test_dense_list_all_null_fits_optional_heap_items`: `passed`
  - `tests/xsh/enum-value-expressions.xsh::test_enum_payload_values_survive_bindings_and_collections`: `passed`
  - `tests/xsh/enum-value-expressions.xsh::test_enum_values_from_expressions_keep_their_variant`: `passed`
  - `tests/xsh/enum-value-expressions.xsh::test_enum_values_match_the_same_in_statements_and_expressions`: `passed`
  - `tests/xsh/lazy-boolean-expressions.xsh::test_lazy_boolean_values_decide_both_sides`: `passed`
  - `tests/xsh/lazy-boolean-expressions.xsh::test_lazy_boolean_values_short_circuit`: `passed`
  - `tests/xsh/lint-enum-test-chain.xsh::test_enum_test_chain_accepts_tests_of_different_values`: `passed`
  - `tests/xsh/lint-enum-test-chain.xsh::test_enum_test_chain_reports_repeated_pattern_tests`: `passed`
  - `tests/xsh/profile-compare.xsh::test_profile_compare_matches_a_qualified_sampling_site_by_location`: `passed`
  - `tests/xsh/try-capture.xsh::test_try_explicit_nominal_union_preserves_return_local_and_cleanup_errors`: `passed`
  - `tests/xsh/try-capture.xsh::test_try_explicit_nominal_union_rejects_uncovered_sources`: `passed`

Release fixture and release receipts:

- `campaign/cases/fixtures/release/xsh-release-df05e890cc1d518343944e3108c311a11b852ac7-aarch64-apple-darwin` replaces the
  cbfcff17 fixture: strict-closure `--profile dist` build of the new revision on f2-dev
  (Linux arm64) with `qualification/release/build-release.sh` + packaging; the closure audit
  has 0 dynamic-lookup imports and the unchanged Security/CoreFoundation/libiconv allowlists.
- `build.xsh_release.v1` oracle receipt re-recorded on the new epoch; the frozen workload
  stdout sha256 stays `6a39b667df3b57d6678e34a16922c4d48e419f88bbcb06e1b0c2470411fae82b` (the
  new release `xsh` executed natively prints the same workload output).

### Procedure note (xsht setgid test)

`xsht::xsht::test::tests::native_test_root_clears_inherited_setgid_without_changing_access` (new
in this revision) creates its scratch under the checkout's in-tree `.work/tmp` and expects
`S_ISGID` to survive a chmod to `0o2755`. The canonical oracle checkout
`/private/tmp/xsh-oracle/src` is under `/private/tmp` (group `wheel`, not one the oracle user
belongs to), where macOS strips `S_ISGID` (observed `0o755`). This is the same host property as
the existing `TMPDIR` requirement in `dev-evidence.md`; `qualification/xsh/scripts/oracle_run.sh`
now sets the group of `<checkout>/.work/tmp` to the user's primary group (and `g+s`) before
running. After that procedure fix the recorded receipt for `xsh.suite.crate.xsht.v1` is
653 passed / 3 skipped / 0 failed. No source or test is edited.

## cli.xsh.*

The five `cli.xsh.*` cases keep `campaign/cases/fixtures/bin/xsh_prebuilt`, the upstream
`release-cbfcff17` aarch64-apple-darwin release binary (MIT, sha256 `0db586ff…`). Their
receipts were re-recorded on the new epoch and are byte-identical in evidence (same
stdout/stderr/exit); the fixture is NOT rebuilt at the new revision in this lane.

## Preservation of cbfcff17 evidence

All `cbfcff17` receipts are preserved unedited under
`campaign/cases/oracle/archive/cbfcff17/` (24 `xsh.suite.*`, 3 `xsh.release.*`, the
native-hardware release receipt, 5 `cli.xsh.*`, `build.xsh_release.v1`, a 33-row
`index.tsv` copy and README), and also inside the full old-epoch archive
`campaign/cases/oracle/archive/darwin27.3-26C62/`. **No further qualification cycles are run
on `cbfcff17`** — the frozen corpus is the new revision from here on. Historical docs that
describe the cbfcff17 freeze (F3/F4 qualification records, dev-evidence) stay as recorded
and are not rewritten.

## Digests

- old source archive: sha256 `48f548139f1f8f88fa2d644e48a629afeecabb4680f77608eb8e6251891cc7b2`
- new source archive: 23,730,669 B sha256 `8786d24b3b0d3221812372c4093e9c28d6e6aa33ef24c9bb3b2a24b26ecea89a`
- new manifests: `qualification/xsh/manifests/index.tsv`
- new oracle receipts: `campaign/cases/oracle/index.tsv` (epoch `darwin27.3.1-26C91`)
- baseline: `campaign/baseline/baseline.json` (regenerated)
