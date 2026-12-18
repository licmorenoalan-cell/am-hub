# Calendar status colors — local review

Base main: 8b023d241660b19574e30b1fb34d4f860b029a6f (PR68), whose Streamlit
runtime was verified during the preceding deployment. Remote main remains this SHA.
The base board uses one amber CSS rule for every state, including Aprobado.

Minimal change: add am-board-authorized only when raw state is Aprobado,
with foreground #166534 and background #dcfce7. Enviado keeps the existing
#69440c / #fef3c7. Labels, all other states, tenant permissions, actions and
network card colors are unchanged. No migration or data updates.

Verification: 9 calendar AppTests passed; git diff --check passed. Real Chrome
on loopback fixture invoking calendar_view with synthetic client and SQLite:
1440x950 desktop and 390x844 mobile, labels visible and distinct. Computed DOM
colors match the CSS. Relative-luminance text contrast: amber 7.75:1, green 6.49:1.
Temporary server stopped. No client accounts or production records used.
The full suite was not repeated for this narrowly visual change. No live
synthetic account was created in production; verification used its source locally.

Historical approvals: no supported administrative registration flow found.
Editorial.transition explicitly rejects Aprobado and Cambios solicitados unless
role is cliente (am_hub_editorial.py). Approval date is current time; _event records
current actor, action, version, note and time. There is no distinct historical
approver/source contract. import_legacy delegates to save_piece and creates a
new draft; it does not register a historical approval. Historical calendar/report
projection can display legacy approved states, but is not an audited approval
registration workflow for current pieces. No impersonation or data changes made.

Status: prepared only, no push/PR/deployment; separate approval is required.
