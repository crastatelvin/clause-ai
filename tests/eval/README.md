# Annotated evaluation dataset

Ground truth for evaluating the risk engine and the model, written by hand and
never copied from current engine output.

```
tests/eval/contracts/<id>.txt   the contract
tests/eval/expected/<id>.json   what a reviewer says is wrong with it
```

Each annotation is validated by `clauseai.eval.load_dataset` before any test
runs, so a typo in a dataset row fails the build instead of quietly weakening
an evaluation.

| field | meaning |
| --- | --- |
| `id` | must equal the contract file stem |
| `document_type` | `nda`, `msa`, `saas`, `employment`, ... |
| `dimensions` | dimensions the contract exercises |
| `expect_rules` | rule ids that must fire, with the dimension and severity declared in the pack (recall) |
| `forbid_rules` | rule ids that must not fire (precision, negative controls) |
| `expect_missing` | protection ids that must be reported missing |
| `forbid_missing` | protection ids that must not be reported missing |
| `score_range` | inclusive band the overall score must land in |

## Dataset

| contract | intent |
| --- | --- |
| `nda_balanced` | clean mutual NDA; negative control |
| `nda_perpetual` | perpetual confidentiality, broad sharing, unlimited liability |
| `saas_one_sided` | supplier-favourable subscription terms, eight findings |
| `consulting_ip_grab` | broad IP assignment, penalty-style late charge, personal guarantee |
| `employment_noncompete` | worldwide three-year non-compete, IP grab, arbitration |
| `vendor_balanced` | clean MSA; negative control |
| `loan_personal_guarantee` | personal guarantee, uncapped liability, amendment right |
| `msa_auto_renew` | auto-renewal, as-is warranty, one-way fees, change of control |
| `license_anti_assignment` | one-sided assignment, 90-day payment, amendment right |
| `dpa_data_sharing` | unlimited processor liability, broad disclosure, 90-day payment |
| `reseller_termination` | single finding: supplier-only termination |
| `sow_short_clean` | clean SOW; negative control |

Three contracts are deliberately clean. A dataset made only of bad contracts
measures nothing about precision, and false positives are the failure mode a
contract reviewer notices first.

## Deliberate traps

* `consulting_ip_grab` contains an attorney-fee clause that favours the
  consultant, so it must not fire `one_way_attorney_fees`.
* `loan_personal_guarantee` accelerates the loan rather than terminating it, so
  `unilateral_termination` must stay quiet.
* `reseller_termination` has 45-day payment and English law, both outside the
  pack's flagged scope.
* `employment_noncompete` must not report `payment_terms` missing: salary is
  not an invoice process.

## Baseline

| stage | true positives | false positives | false negatives | precision | recall | F1 |
| --- | --- | --- | --- | --- | --- | --- |
| M3-12, before the rule repair | 20 | 1 | 16 | 0.95 | 0.56 | 0.70 |
| M3-15, after the rule repair | 36 | 0 | 0 | 1.00 | 1.00 | 1.00 |

The dataset is now **in-sample**: the rule repair in M3-15 was written against
the wording it surfaced, so 1.00 measures that the fixes work and that nothing
regressed, not how the pack performs on unseen contracts. Adding contracts is
what keeps this number meaningful; see "Growing the dataset" below.

## Gaps the dataset surfaced, and their fixes (M3-15)

| rule | gap | fix |
| --- | --- | --- |
| `payment_delay` | only `net 90` wording | also "within 60/75/90/120/180", "within ninety (90)" |
| `unilateral_amendment` | required "modify" | also "may amend ... at any time", "... continued use constitutes acceptance" |
| `auto_renewal` | required "automatically renew" | also "renews automatically", "renew ... for successive terms" |
| `ip_assignment` | required "assigns all rights" | also "assigns to X all right, title, interest", "sole property of Employer" |
| `non_compete_broad` | required digits before "years" | accepts word numbers ("three (3) years") |
| `liquidated_damages` | required the literal phrase | also "late charge/late fee/penalty ... damages, estimate of" |
| `personal_guarantee` | required "personal guarantee" | also "undersigned ... unconditionally guarantees", "personally guarantees" |
| `unlimited_liability` | required "liable for all" | also "liability ... is unlimited / without limitation", and indemnity context |
| `anti_assignment_one_sided` | required "shall not assign" | also "may not assign ... without prior written consent" |
| `governing_law_unfavorable` | false positive on English law | negation now suppresses a pattern that overlaps the match, not only one that contains it |

The `consulting_ip_grab` annotation also changed: 60-day payment is now counted
as an unfavourable term, consistently with `msa_auto_renew`, instead of being
listed as forbidden.

## Growing the dataset

The measurement stops being an estimate as soon as the annotations were used to
write the fixes. Add contracts that were **not** used to repair a rule, keep the
expect/forbid lists hand-written, and never copy engine output into an
annotation.
