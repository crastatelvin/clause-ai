# Risk taxonomy

Every finding has one dimension and one severity. The score is a triage signal
computed from both, plus missing protections; it is not a legal conclusion.

## Dimensions

| Dimension | What it covers |
| --- | --- |
| `liability` | indemnities, caps, unlimited or uncapped exposure, consequential damages |
| `termination` | termination rights, notice, auto-renewal, survival |
| `ip` | ownership, assignment, licences, work product, moral rights |
| `non_compete` | competition, non-solicit, exclusivity, geographic or temporal scope |
| `dispute` | governing law, venue, arbitration, class-action waivers, jury waivers |
| `payment` | fees, late payment, set-off, price changes, audit |
| `confidentiality` | definition and duration of confidential information, permitted use |
| `warranty` | representations, warranties, disclaimers, "as is" |
| `force_majeure` | excused performance, notice, termination for prolonged events |

## Severities

| Severity | Weight | Meaning |
| --- | --- | --- |
| `critical` | 25 | one-sided or unlimited exposure that a reviewer must change |
| `high` | 12 | clearly unfavourable term, negotiable |
| `medium` | 5 | unusual or one-sided but survivable |
| `low` | 2 | worth noting, rarely worth negotiating alone |

Weights can be overridden per jurisdiction pack. `critical` findings also raise
the floor of the overall score, so a single critical term cannot be hidden by
many low ones.

## Score bands

| Range | Level | Reading |
| --- | --- | --- |
| 80-100 | `CRITICAL` | do not sign without changes |
| 60-79 | `HIGH` | negotiate before signing |
| 35-59 | `MEDIUM` | review and clarify |
| 0-34 | `LOW` | ordinary commercial risk |

`risk_score.formula_version` identifies the formula. Stored reports keep the
score they were generated with; a rescore is explicit, never silent.

## Missing protections

The pack also lists protections a contract of that type usually has: limitation
of liability, termination for convenience, confidentiality carve-outs, IP
assignment, governing law, notice, severability, entire agreement, and
assignment. Each missing protection adds to the score and appears in
`missing_clauses` with a recommendation.

## Confidence

`confidence` is the rule's precision estimate on the annotated set, not the
model's certainty. Treat anything below 0.6 as "read the excerpt and decide".
