# Core standard: UX and UI

Applied by the `ux-reviewer` (blocking) to items with a user-visible change. See `../README.md`. The reference for look and behaviour is the repo's `design_reference` if set, otherwise its existing UI. A new visual pattern is never introduced by an agent on its own; it goes to the owner.

| Id | Rule | Sev | Check |
|---|---|---|---|
| UX-01 | Reuse the existing design system, components, tokens and patterns. A new pattern is proposed in the plan and approved by the owner | M | review |
| UX-02 | Every state is designed and implemented: loading, empty, error, success, partial data, offline or slow network where relevant | M | review |
| UX-03 | Accessibility to WCAG 2.2 AA: everything usable by keyboard, visible focus, sufficient contrast, labels and names for controls, text alternatives, no information by colour alone, reduced-motion respected. Anything that cannot be operated by keyboard or assistive tech blocks | B (operability), M (other) | tool where configured, review |
| UX-04 | Forms: visible labels, inline validation with clear messages, input preserved on error, sensible defaults, no silent data loss | M | review |
| UX-05 | Destructive or irreversible actions ask for confirmation or offer undo, and say what will happen | M | review |
| UX-06 | Copy is clear, consistent with the product glossary, in the product's language, and ready for localisation (no hard-coded strings where the repo localises). Domain and legal terms come from the repo's own docs, never invented | M | review |
| UX-07 | Responsive and platform conventions: works at the supported viewports and devices; follows platform norms (touch target size, safe areas, back behaviour) | M | review |
| UX-08 | Feedback and perceived performance: visible progress for operations over about one second, no layout shift, no blocking the interface on background work | m | review |
| UX-09 | Error messages say what happened and what the user can do next, with no internals or codes alone | M | review |
| UX-10 | Visual consistency: spacing, typography and colour from tokens, no magic values, aligned with neighbouring screens | m | review |
| UX-11 | Evidence in the PR: screenshots or recordings of every changed screen and state, or a stated reason why not; manual acceptance criteria carry their evidence | M | review |
| UX-12 | No dark patterns: no manipulative defaults, hidden costs or opt-outs, false urgency; monetisation and engagement design follow the repo's pillars (for example a premium game has no free-to-play mechanics) | B | review |
| UX-13 | Information density and hierarchy suit the user's task; the primary action is obvious; critical data (dates, deadlines, amounts) is unambiguous in format and timezone | M | review |
| UX-14 | Games and real-time interfaces: input latency and responsiveness, readable HUD at target resolutions, pause and interruption handling (calls, backgrounding) | M | review |

## UX checks at spec and plan time (ux-reviewer, mode `spec/plan`)

- Which screens and flows change? Are all states listed in the acceptance criteria?
- Is an existing component reused for each element, or is a new pattern requested?
- Are copy, accessibility, responsive behaviour and evidence planned?

## Gap

Repos without a written design reference start from their existing UI. The standards gap report proposes a short `DESIGN.md` per repo with interface repos (tokens, components, tone, accessibility target); the owner decides if it becomes a work item.
