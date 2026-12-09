# BOESL Overseas Smart Job Alert V1.0

Independent free-stack monitoring of BOESL overseas recruitment. Government and private job alert repositories are unchanged.

## Sources
- OEP: https://www.oep.gov.bd/job-circulars — paginated public index, BOESL/RL0147 only; detail, circular ID, destination, employer, posts, salary, deadlines.
- BOESL notices: https://boesl.portal.gov.bd/pages/notices — dated overseas recruitment notices and PDF links where exposed.
- BRMS: https://brms.boesl.gov.bd/ — public listing/detail links. Dynamic or unavailable listings are reported as limited coverage.

## Schedule and delivery
08:00, 12:00, 16:00 and 20:00 Asia/Dhaka (02,06,10,14 UTC; GitHub may delay). Repository secrets TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID. No paid AI API or extra credentials. Use standard public hosted runners.

First successful scan of each source records a silent baseline. Later scans send unseen same-day dated circulars or unseen undated OEP/BRMS listings with explicit nonexpired deadlines, labelled first detected rather than published today. Old/expired/future dated entries and repeat notices are withheld. Undated listings may be older newly indexed posts. Sources that were offline first establish their own silent baseline when available. Permanent hashes in data/history.json track URLs, reference numbers, PDF links and exact employer/title/deadline identities. Do not reset history. No empty notifications, weekly repeats or deadline re-sends. Shared identifiers can group posts; different sources without a common identifier may still overlap.

Reports include original currency salary, country, employer, post, vacancy, application window, source links, conditions when present, and career-related keyword priority (not an eligibility assessment). Missing details are marked. PDF contents are not parsed. Verify costs and eligibility in the official notice. Never pay brokers.

## GitHub Actions
Run workflow with dry-run, delivery-test or live. Dry-run does not send or write history; explicit delivery-test sends one diagnostic. Initial authorized deployment runs tests, a silent source baseline, and a one-time diagnostic. Normal code pushes test only. Live scans commit history after successful or uncertain deliveries; runner interruption or history push failure can still cause duplicates or lost alerts. Uncertain delivery is quarantined rather than retried automatically. Total source failure exits nonzero, partial availability is flagged. Source coverage is not guaranteed.

## Local tests
`python -m pip install -r requirements.txt`
`python -m unittest -v`
`python job_alert.py --mode dry-run`

Synthetic test fixtures do not substitute for live source verification. GitHub service limits and free tier terms can change.

## Production QA hardening — BOESL V1.1
Current scheduled start (Bangladesh time): 08:19, 12:19, 16:19, 20:19. This supersedes the original top-of-hour times; staggered minutes reduce peak-hour queue contention but GitHub does not guarantee exact timing. Live delivery fails closed if the permanent history is absent. Ambiguous Telegram responses are quarantined in history instead of automatically replayed (possible missed delivery; inspect Actions errors). Do not delete or restore an older history file. Strict freshness rules and no empty report behavior are retained. No paid dependencies added.
