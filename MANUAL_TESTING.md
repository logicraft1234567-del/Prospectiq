# Manual end-to-end test guide

Prepare: `python manage.py migrate && python manage.py runserver`. Keys are optional; steps marked **(needs key)** require them.

1. **Landing** `/` — intro curtain plays once per session; hero video loops; scroll: each chapter shows a still frame, tilts flat, becomes video that scrubs with scroll (timecode and checklist advance); "Play this frame" plays in place; scrolling takes over again. Resize < 900px: chapters stack and clips autoplay. Toggle theme.
2. **Register** `/register/` — weak password rejected; duplicate email rejected; success lands on ICP builder. **Log out** (button in sidebar), **log in**, try wrong password. **Password reset** prints an email in the terminal.
3. **ICP** — fill the form, move the weight sliders (total updates), save. Create a second profile and make it default.
4. **Manual prospect** — Discover → Manual entry. Add the same website again → duplicate error.
5. **CSV** — Discover → CSV import. Use a file with a missing name, a bad URL and a repeated site. Map columns → Validate (ready/duplicate/invalid table) → Import. Skipped rows are listed.
6. **Website research** — Discover → From a website, enter a real public site. Watch Agent Activity: timeline updates live. Re-open the prospect → Evidence tab: quotes, source URLs, "Publication date unavailable" where no date exists. Try `http://localhost` or `http://169.254.169.254` → blocked with a clear message.
7. **Web discovery (needs key)** — Integrations: paste Tavily key → Save & test connection (badge turns Connected only on success). Discover → Web research → Start. Close the tab mid-run, come back: job continues. Cancel/Retry from the job page.
8. **Intelligence** — open a prospect: score ring + per-dimension reasons, mismatches, signals (classified), contacts ("Not found" when absent, "Listed publicly" with source when found).
9. **Outreach** — Outreach Studio → generate (each tone/channel). Edit and save (history appears), approve, "Mark as sent manually" (confirmation dialog; optionally sets Contacted). Verify generating a draft alone never changes prospect status. Copy button works.
10. **Pipeline** — My Prospects: filters, sort, pagination, bulk tag/status/export, board view drag-and-drop (or status menu).
11. **Analytics** — date presets, "View as table" toggles, CSV export. With no data: empty states, no invented rates.
12. **Settings** — profile, theme (system/light/dark), password change, JSON export, account deletion (requires typing DELETE + password).
13. **Isolation** — log in as a second user and try another user's `/prospects/<id>/` or `/api/prospects/<id>/` → 404.
14. **No AI key** — remove `GROQ_API_KEY`: jobs still complete; executions show "Rule-based"; drafts say "Template draft".
