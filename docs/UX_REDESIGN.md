# ClauseAI UX Redesign — "Chambers" (v2.1)

## 1. Research & audit of v2.0.3

Reviewed every route at 1440×900 (`/library`, `/upload`, analysis overview /
findings / document / chat, `/compare`, `/settings`, `/account`, `/onboarding`,
auth and recovery screens) plus the shared shell, dialogs, toasts, and the
design-system catalogue at `/dev/ui`.

Findings that drove the redesign:

| Area | Problem in v2.0.3 | Direction |
| --- | --- | --- |
| Identity | Cream/espresso palette is pleasant but visually flat; geometric `Syne` headings compete with `IBM Plex Serif` body. | Keep the warm tactile paper feel, shift to ink + evergreen + brass with a dark solid navigation rail and stronger editorial hierarchy. |
| Shell | Sidebar is a light, text-heavy list with Unicode glyphs; no grouping, no workspace context, weak active state. | Split navigation into Workspace / Account groups, SVG iconography, an inset active state, brand lockup, and a privacy footer card. |
| Topbar | Three loose controls with no context; command palette trigger dominates. | Quiet command trigger, live engine status pill with pulse, theme toggle with tooltip, and context label. |
| Library | Jump from header to filter card to table; no overview or signal at a glance. | Add a compact KPI strip (analyses, completed, critical/high, documents), status filter chips, refined table rows with risk meter, and mobile card reflow. |
| Upload | Two generic cards + form grid; dropzone is a dashed box with an arrow glyph. | Three-step visual flow (Select → Configure → Analyze), large editorial dropzone with animated idle ring, option cards with depth hints, sticky action bar, and privacy assurance card. |
| Analysis | Sticky header, severity counts and tabs are serviceable but dense; overview is four stacked cards; findings look like default disclosures; document view has no reading rhythm. | Report "briefing": score medallion with animated ring, severity strip, segmented tab bar with counts, 2-column overview grid, animated risk gauge & radar, severity-colored finding cards, paper-style document viewer with margin minimap, and a chat workspace with suggestions and composer. |
| Compare | Plain selects and stacked cards. | Before/after scoreboard hero with direction badge, visual selectors, and grouped diff cards with animated bars. |
| Settings | Tabs and cards, but every section looks identical and dense. | Settings header with status summary, pill tabs with icons/count hints, section cards with clearer KV grids, grouped destructive zone. |
| Account | Several similar cards stacked in one column. | Profile identity header with avatar monogram, two-column account grid, session/token rows with clear metadata, danger zone separated visually. |
| Auth / first-run | Split card is clean but generic; brand panel is a large block of text. | Editorial brand stage with atmospheric gradients, feature/trust list, local-only badge, form card with refined labels, password meter, and staggered entrance. |
| Onboarding | Two-column stepper + card; functional but unstyled compared with the rest. | Full-width setup workspace with progress ring/rail, numbered stepper, richer detection cards and sticky navigation. |
| Primitives | Dialog lacks overlay/backdrop treatment; badges/tabs/buttons have minimal states; no shared motion vocabulary. | Rebuild tokens and all primitives with layered surfaces, crisp focus rings, dark-mode parity, and reduced-motion-safe micro-interactions. |

## 2. Design direction — "Chambers"

A senior, editorial legal workspace: calm parchment canvas, near-black ink,
deep evergreen for action and trust, brass for accents, and a dark ink
navigation rail that anchors the product. The interface should feel like a
well-set chambers brief: generous margins, precise metadata, serif display
headings, quiet monospace labels, restrained color reserved for risk and state.

### Palette

| Token | Light | Dark | Use |
| --- | --- | --- | --- |
| `--bg` | `#f3f0e9` | `#0d1014` | Canvas |
| `--bg-card` | `#fbfaf7` | `#141920` | Cards / panels |
| `--bg-elevated` | `#ffffff` | `#1a212a` | Popovers, inputs, raised surfaces |
| `--ink` | `#11161d` | `#eef1f4` | Primary text |
| `--ink-muted` | `#5c6572` | `#9aa5b4` | Secondary text |
| `--brand` | `#145c49` | `#5ec7a6` | Action, focus, active nav |
| `--brass` | `#9a6b24` | `#d6a85a` | Eyebrows, editorial accents |
| `--nav-bg` | `#11161d` | `#090c10` | Sidebar rail |
| risk scale | crimson / burnt orange / ochre / evergreen | brightened accessible variants | Severity only |

### Typography

- Display serif: **IBM Plex Serif** (500/600), tight tracking, for page and
  card headings and document reading.
- UI sans: **Syne** (400/500/600) for navigation, buttons, labels.
- Data mono: **DM Mono** (400/500) for IDs, counts, metadata, eyebrows.
- Fluid page title `clamp(1.9rem, 2.6vw, 2.6rem)`, card title 1.05–1.2rem,
  eyebrow 0.67rem uppercase 0.16em tracking.

### Surfaces, radii, elevation

- Radii: 6 / 9 / 13 / 18 / 24 / pill.
- Cards: 1px border, subtle top highlight, two-layer shadow; hover lift
  `-2px` with brand-tinted border.
- Controls: 36px md, 44px lg, 30px sm; visible 2px focus ring offset 2px.
- Sidebar: dark rail, inset active pill with brand indicator bar.

### Motion vocabulary

All motion is CSS-driven, runs 140–600ms, and is disabled under
`prefers-reduced-motion: reduce`.

- `--ease-out: cubic-bezier(0.16, 1, 0.3, 1)`
- Page enter: fade + 10px rise.
- Stagger reveals: cards/stats/rows with small 40–60ms delay steps.
- Button press: 1px lift on hover, scale 0.975 on active; primary sheen sweep.
- Nav: icon nudge + active bar scale-in.
- Inputs/selects: border tint + soft brand ring transition.
- Dialog: scale/translate/opacity enter; backdrop fade via `::backdrop`.
- Toasts: slide/fade from right.
- Risk gauge: stroke draw on mount; radar shape fade/scale; bars grow from 0.
- Skeleton shimmer and live status dot pulse.
- Disclosure cards reveal body with a short fade/slide.

## 3. Page-by-page plan

1. **App shell** — dark grouped sidebar with SVG icons, workspace label,
   privacy footer; slim translucent topbar with palette trigger, status pill,
   online pill and animated theme toggle; route transition wrapper.
2. **Command palette & dialogs** — styled native dialog, backdrop blur,
   keyboard hints, icon rows, responsive panel.
3. **Auth (login, register, first-run, forgot, reset)** — split editorial
   stage with atmospheric gradient + feature bullets + local-only pill; form
   panel with animated focus fields, password strength meter, recovery grid.
4. **Onboarding** — setup workspace with progress header, numbered rail with
   active/completed states, detection summary cards, action footer.
5. **Library dashboard** — header + KPI strip, filter toolbar with status
   chips synced to the existing select, refined table with risk meter and
   inline actions, card reflow under 720px.
6. **Upload** — 3-step indicator, large dropzone with animated state, option
   grid with depth help, staged progress card, sticky action bar and privacy
   note.
7. **Analysis** — report header with score medallion, metadata chips and
   export actions; severity strip; segmented tabs; overview score card +
   radar + missing protections + narrative + coverage; findings filter bar +
   animated disclosure cards; document reader with toolbar, minimap, paper
   column and highlight styles; grounded chat with suggestion cards, chat
   bubbles, citation chips, composer.
8. **Compare** — before/after scoreboard, selectors, diff cards with colored
   deltas and empty-state illustration.
9. **Settings** — status summary strip, pill navigation, structured panels,
   appearance swatches, destructive confirm zone.
10. **Account** — monogram identity header, profile/security/tokens/danger
    sections in a responsive grid with improved session/token rows.
11. **Dev UI** — catalogue updated to present the new motion and primitives.

## 4. Engineering rules

- No new runtime or network dependencies (self-hosted fonts only, CSS motion
  only, no CDN).
- Keep existing accessible roles, IDs, and class hooks asserted by tests
  (`ui-card__title`, `finding-counts__item`, `library-table__delete`,
  `chat__suggestion`, `a.btn-primary`, etc.).
- Tokens in `tokens.css` / `theme.css`; primitives in `ui.css`; shell in
  `shell.css`; page patterns in `pages.css`; auth in `auth.css`; account in
  `account.css`. No ad-hoc magic colors in page CSS.
- Preserve dark-mode contrast and `prefers-reduced-motion` fallbacks.
- Verify with Vitest, Playwright e2e, typecheck/build, and real browser
  screenshots at 1440×900 and 390×844 in light and dark themes.

## 5. Implementation & verification

Implemented in one scoped change across the frontend without adding any runtime
dependency:

- **Foundation**: `theme.css` (Chambers light/dark palettes, ink rail,
  evergreen/brass accents), `tokens.css` (spacing, radii, motion, layout),
  `motion.css` (shared keyframes, stagger, reduced-motion guard), `global.css`,
  and `ui.css` (buttons, cards, badges, tabs, native dialog + backdrop,
  skeletons, empty/error states, progress, toasts).
- **Components**: inline SVG `Icon` set (no remote assets), restructured
  `Dialog`, `EmptyState` glyph, preserved test-facing class/ARIA hooks.
- **Shell**: dark `Chambers` sidebar with workspace card, grouped navigation,
  SVG icons, privacy footer and mobile close; topbar with page context,
  command palette trigger, pulsing engine status, theme toggle; restyled
  command palette.
- **Auth & onboarding**: editorial split auth stage with atmospheric brand
  panel, assurance cards, local-first badge, refined fields, password meter,
  recovery codes; full-height onboarding workspace with progress bar and
  numbered rail.
- **Workspace**: Library KPI strip, filter toolbar, refined table with risk
  meter and mobile card reflow; Upload 3-step flow, redesigned drop zone,
  option hints, sidebar assurance cards; Compare before/after picker and diff
  cards; Settings vertical tab rail; Account identity hero with two-column
  cards and full-width danger zone.
- **Analysis**: sticky report header with animated score ring, severity strip,
  pill tabs, animated risk gauge and radar, findings toolbar with staggered
  disclosure cards, paper document reader with margin minimap and highlight
  legend, grounded chat workspace with suggestion cards, citation chips, and
  composer.
- **Dev catalogue**: `/dev/ui` now presents the primitives using the same
  design system and motion states.

Verification run in this change:

| Check | Result |
| --- | --- |
| `npm --prefix web run typecheck` | pass |
| `npm --prefix web run build` | pass |
| `npm --prefix web test` | 128 passed (21 files) |
| `npm --prefix web run e2e` | 18 passed |
| axe (WCAG 2 A/AA) on app routes, light + dark | 0 serious/critical violations |
| `./scripts/verify.sh --full` | pass (1149 pytest, 128 Vitest, 18 Playwright, offline scan) |
| Browser review | desktop 1440×900 + mobile 390×844, light + dark screenshots reviewed; no horizontal overflow |

Motion is CSS-only and disabled under `prefers-reduced-motion: reduce`; colour
contrast was tuned against axe (ink-faint darkened for small metadata, nav
hints lifted, disabled primary buttons given a readable disabled treatment).
