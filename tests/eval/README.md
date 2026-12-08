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

## Current baseline (rules only)

Measured at M3-12, before any rule repair:

| metric | value |
| --- | --- |
| true positives | 20 |
| false positives | 1 |
| false negatives | 16 |
| precision | 0.95 |
| recall | 0.56 |

Known gaps the dataset surfaced, to be fixed with the rule tests in M3-15:

* `payment_delay` only matches `net 90` style wording, so "within ninety (90)
  days of receipt" is missed (4 contracts).
* `unilateral_amendment` looks for "modify" but not "amend".
* `auto_renewal` requires "automatically renew", not "renews automatically".
* `ip_assignment` requires "assigns all rights", not "assigns to Client all
  right, title, and interest".
* `non_compete_broad` requires digits before "years", so "three (3) years" is
  missed.
* `liquidated_damages` only matches the literal words "liquidated damages".
* `personal_guarantee` misses "The undersigned individual personally
  guarantees".
* `unlimited_liability` misses "liability ... is unlimited".
* `governing_law_unfavorable` fires on English law even though the pack lists it
  as acceptable (the one false positive).
