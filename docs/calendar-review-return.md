# Return to the client calendar after a review decision

Base: 793d337f80a157b330a1af696c98543fe6dc5e2a (main after PR #67).
Scope: client calendar only. No migration, permissions, delivery, or editorial rules changed.

The public calendar entry point preserves its original route before normalizing the
legacy approvals board. A successful domain transition closes the detail and adds a
one-use confirmation scoped to client and actor. Month/week/filter state is retained.
The callback runs only after transition returns. Validation, permission, concurrency,
and persistence exceptions use the existing error handling and leave the detail and
comment unchanged. Approval-origin views retain their existing manual navigation.

Verification, 18 December 2026:
- Full suite: 544 passed, 33 subtests passed, 1 skipped (unavailable local fiscal
  pilot certificate in tests/test_fiscal.py:287). No failing tests.
- 9 calendar UI AppTests: authorize, request changes, required comment, nonempty
  network filter and week preservation, simulated SQLAlchemy failure on both
  decisions retaining comment/detail, legacy approval origin, client isolation,
  private/cancelled pieces, closed review and existing staff controls.
- Real Chrome against temporary loopback Streamlit, actual calendar_view and
  Editorial service with synthetic SQLite: authorize on desktop returned to
  21–27 December with confirmation and updated chip. At 390x844, blank comment
  stayed in detail; valid request returned to same week with Changes requested.
  The next piece could be opened after the first decision. No Canva link opened.
- git diff --check passed. Temporary HTTP process stopped, port 8552 closed.

Limits: fixture invokes the real calendar module, not app.py/login bootstrap.
No production UI, client identity, production database or PostgreSQL test used.
The write/transaction implementation is unchanged. Persistence failure is injected
in AppTest; the browser path tested successful SQLite transactions and validation.
No push, PR, deployment, real decisions or notifications performed.

Reproduce from checkout with existing test dependencies:
  PYTHONPATH=.:/tmp/amhub-fixed-art-deps STREAMLIT_GLOBAL_DEVELOPMENT_MODE=false \
  /Users/alanmoreno/.cache/codex-runtimes/codex-primary-runtime/dependencies/python/bin/python3 \
  -m pytest tests -q -rs --tb=short
