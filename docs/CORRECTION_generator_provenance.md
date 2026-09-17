# Correction — the generator IS recorded in the release (2026-09-02)

Several documents in the E-series state that the generator's model string is
not recorded anywhere in the release, and that the disjointness tests against
the generator therefore rest on an asserted identity. Specifically:

- `docs/prereg_crossprovider.md` sections 7 and 8(c) ("No disjointness check
  exists" is still true as of E0; "the generator's model string is not
  recorded" is not);
- `docs/prereg_crossprovider_followup.md` section E1.2;
- the commit messages for `f1aa9bd` and `2837e35`;
- earlier revisions of `crossprovider_disjointness.py`'s docstring and
  printed caveat.

**That claim is wrong, and the error was ours.** The released benchmark,
`data/crossval/crossval100.jsonl`, carries
`provenance.generator_provider = "deepseek"` and
`provenance.generator_model = "deepseek-chat"` on **all 50 generated
entries** — exactly as the paper's Appendix F item (2) says. The mistaken
claim came from inspecting the intermediate file
`data/crossval/crossval_generated.jsonl` (0/50 entries carry the fields)
instead of the released benchmark, and from the empty local runs database.

Consequences, in both directions:

1. **E1's identity basis is stronger than pre-registered, not weaker.** The
   model string called in E1 (`deepseek-chat`) matches a release-recorded
   generator identity, not merely a task-brief assertion.
   `crossprovider_disjointness.py` now cross-checks its `--generator`
   argument against this record at run time.
2. **One E1 caveat survives unchanged:** `deepseek-chat` is a provider-side
   alias observed to resolve to `deepseek-v4-flash` at E1 time, months after
   generation. The release pins the *string*; the alias does not pin the
   *weights*, so E1 remains a family-level control rather than a
   self-preference test. (This is the same string-vs-weights gap that E7
   measured directly for `kimi-k2.6`.)
3. Pre-registration documents are frozen and are **not** edited
   retroactively; this file is the correction of record, and the
   disjointness script's docstring points here.

No number in any verdict changes: the disjointness outcomes (pass for
E0/E2/E3/E5 candidates, designed-fail for E1) are identical under the
corrected provenance basis.
