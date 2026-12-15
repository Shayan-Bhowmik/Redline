# Redline design direction (P5-01)

Status: **approved by the owner on 2026-12-15**, as shown in the mockup images (accent red `#FF3B4E` used sparingly, white smoke). UI work (Phase 5) follows this document.

Made with the UI UX Pro Max skill after browsing both PRD references and, at the owner's request, the Framer template **Portfolite** (2026-12-15, built-in browser). On 2026-12-15 the owner chose Portfolite's visual style as the model for Redline. This document describes how Redline matches that style closely while staying our own work.

## 0. Ground rule: match the style, not the files

The owner asked for Portfolite's design and style. Redline reproduces the **style** faithfully: the black canvas, the moving smoke, the type scale, the pill shapes, the card grammar, the spacing rhythm and the motion. Those values were measured from the live preview and are listed in sections 4 to 7.

What is never taken, so the result stays original (CLAUDE.md, PRD 10.2, Framer's template license):
- No file from the template: no HTML, CSS, JavaScript, Framer components, images, logos, videos or 3D assets. Everything is written from scratch in Next.js.
- No text from the template. All wording is Redline's own, written about what Redline does.
- No photos. Where Portfolite shows project photos, Redline shows its own product: PR comments, review summaries and dashboard screens, drawn in HTML.
- The smoke is our own WebGL shader (domain-warped noise), not a video or image from the template.
- Section order and content come from Redline's product, not from a portfolio.

## 1. Reference: Framer 3D templates (interaction ideas)

Browsed: the 3D category grid on framer.com, the Portfolite, NYXORVA, Vesper, Tech Developers and 3D Launch Waitlist template pages, and the Portfolite live preview.

Taken, and why:

| Idea | How Redline uses it | Why |
|---|---|---|
| A large, slowly moving form behind a centered headline (Portfolite's smoke) | The smoke hero (section 3), cursor-reactive | PRD 10.3 asks for a cursor-reactive 3D hero; the owner chose this look |
| Word-by-word reveal of the headline | Each word rises and un-blurs, 70 ms apart | Purposeful motion on first load only |
| Frosted pill badge above the headline | "Review bot for infrastructure pull requests" | Says what the product is before the headline |
| Scroll hint: label, line, mouse icon, line, label | "Scroll down … to see a review" | Leads to the review example right below |
| Big dark rounded cards with a number in the corner | The three "How it works" steps | Calm, readable steps |
| Section titles that fade toward the bottom | Every landing section title and the dashboard page title | Gives depth on a flat black page |
| Tokens that restyle everything | One token file drives the UI and the shader colors | PRD 10.3 "token-based design system" |

Not taken: the portfolio content (case studies, testimonials, pricing), photo grids, scroll-jacking, colorful themes from the other templates.

## 2. Reference: Magnific 3D website templates (visual style)

Browsed: the "3d website templates" results grid on magnific.com.

Taken, and why:

| Idea | How Redline uses it | Why |
|---|---|---|
| Dark base with a soft glow | The smoke is the glow on the landing page; a faint white radial glow tops each app page | PRD 10.3 "soft gradient glow" |
| Frosted glass with a thin light border | Badge, top-bar pills, the "Open the full review" bar, drawers | PRD 10.3 "frosted-glass panels" |
| Depth from light on dark | Card shadows (`16px 24px 20px 8px` at 40 % black) and a lighter card surface | Separates layers without color |

Not taken: candy gradients, multicolor blobs, characters, stock illustrations.

## 3. Hero: the smoke

A full-bleed WebGL canvas behind the hero. White smoke drifts as one long diagonal sheet across a pure black page, brightest toward the sides, darker behind the copy so the text stays readable.

- **Technique:** one fragment shader on a full-screen plane (React Three Fiber, PRD 10.3): fractal noise, warped twice, masked to a diagonal band, with a dark ellipse behind the text and a vignette. No textures, no models, no post-processing.
- **Cursor:** the smoke drifts gently toward the cursor and swirls where it moves (a damped offset fed into the warp). On touch, dragging does the same.
- **Budget:** device pixel ratio capped at 1.5, five noise octaves, rendering paused when the hero is off screen or the tab is hidden.
- **Fallback:** a still image of the same smoke, rendered once from our shader and shipped as a compressed WebP. Used below 768 px, with `prefers-reduced-motion`, or without WebGL. The text never depends on the canvas.
- **Loading:** the shader loads after the page is interactive (dynamic import); the still image shows first, so there is no layout shift.

## 4. Color

Portfolite is black and white. Redline keeps that and adds **one** accent (owner to confirm, section 11).

| Token | Value | Use | Contrast |
|---|---|---|---|
| `bg` | `#000000` | Page | |
| `surface` | `#0D0D0D` | Cards, panels | |
| `surface-2` | `#141414` | Pills, active nav, inputs | |
| `line` | white 8 % | Borders, dividers | decorative |
| `text` | `#FFFFFF` | Headings, body | 21:1 on bg |
| `text-muted` | white 65 % | Body copy, nav links | 8.2–8.6:1 |
| `text-faint` | white 50 % | Metadata, SHAs, axis labels | 5.3:1 |
| `accent` | `#FF3B4E` (red) | Logo slash, badge dot, focus ring, active nav marker, key chart bar | 5.3–6.0:1 on bg and surfaces |
| `sev-critical` | `#FF6B81` | Critical findings | 6.7–7.7:1 |
| `sev-high` | `#FF9F43` | High | 9.0–10.3:1 |
| `sev-medium` | `#F2CC4B` | Medium | 11.9–13.5:1 |
| `sev-low` | `#A7B4C8` | Low | 8.8–10.0:1 |
| `ok` | `#4ADE80` | Clean review | 10.6–12.1:1 |

Contrast was computed with the WCAG 2.2 formula on `#000`, `#0D0D0D` and `#141414`. White 40 % (3.7:1) is not used for text. Severity is always shown with a label or icon too, never by color alone.

## 5. Typography

Measured on the Portfolite preview at a 1024 px viewport.

| Role | Font | Size / line height | Weight | Letter spacing |
|---|---|---|---|---|
| Hero headline | Satoshi | 74 / 74 px (phone 44 / 46) | 400 | −0.5 px |
| Section title | Satoshi | 64 / 64 px (phone 40 / 42) | 400 | −0.5 px |
| Card title | Satoshi | 34 / 40.8 px | 500 | −0.34 px |
| Dashboard page title | Satoshi | 44 / 48 px | 400 | −0.4 px |
| Body, nav, badge | Inter | 15 / 22.5 px | 400 | −0.3 px |
| Button label | Inter (display optical size) | 18 / 28.8 px | 400 | 0 |
| Code, SHAs, rule IDs | JetBrains Mono | 13 / 22 px | 400 | 0 |

Licenses: **Satoshi** is free for commercial use and self-hosting under the ITF Free Font License 2.0 (read on fontshare.com, 2026-12-15). **Inter** and **JetBrains Mono** are SIL OFL. All three are self-hosted with `next/font/local`; no runtime calls to font services.

## 6. Shape, spacing, elevation

| Token | Value | Where |
|---|---|---|
| `radius-btn` | 10 px | Buttons |
| `radius-pill` | 26 px | Badge, eyebrow, segmented controls, the bar on the review card |
| `radius-tile` | 22 px | Dashboard tiles and panels |
| `radius-card` | 30 px | Landing cards, the review card |
| Button | 44 px high, padding 8 × 24 px; edge glow from two soft radial grays (`#A3A3A3`, `#737373`) on a 1 px ring | All primary actions |
| Badge | padding 10 × 16 px, `rgb(10 10 10 / .4)`, `backdrop-filter: blur(68px)` | Hero badge |
| Card | padding 44 × 32 × 32 px, `#0D0D0D`, shadow `16px 24px 20px 8px rgb(0 0 0 / .4)` | Step cards |
| Spacing scale | 4, 8, 12, 16, 20, 24, 32, 44, 56, 96, 120 px | |
| Section rhythm | 120 px above each landing section, 56 px between title block and content | |
| Content width | hero copy 860 px, cards 850 px, review card 1100 px, app main area fluid with 36 px gutters | |

## 7. Motion

- Headline words rise 14 px and un-blur from 6 px, 0.9 s, `cubic-bezier(.2,.7,.2,1)`, 70 ms apart.
- Sections fade up 24 px when they enter the viewport, once.
- Hover on buttons: the edge glow brightens and drifts toward the pointer (200 ms).
- Dashboard: no entrance animation on data, only a skeleton → content cross-fade (150 ms).
- `prefers-reduced-motion`: no word reveal, no fade-ups, still smoke image.

## 8. Components

Built on shadcn/ui and Tailwind, styled with the tokens above: `GlowButton`, `Badge`, `Eyebrow`, `SectionTitle` (fading), `StepCard`, `ReviewCard` (diff, inline comment, frosted bar), `StatTile`, `Panel`, `SegmentedControl`, `SeverityChip`, `DataTable`, `FilterBar`, `Drawer`, `FindingCard`, `SettingsForm`, `Toast`, `Skeleton`, `EmptyState`, `ErrorState`, `WakingState` ("Waking the server, this can take up to a minute"). Charts in Recharts with the severity colors, each with a "show as table" switch. Icons from Lucide (ISC).

## 9. Layouts

Images of these layouts (desktop landing, dashboard Overview, phone) were rendered from an HTML mockup on 2026-12-15 and shared with the owner. The mockup is not product code.

### Landing (`/`)

```
┌────────────────────────────────────────────────────────────────────┐
│ ▬ Redline        How it works  Rules  Reviews  Docs       [Sign in] │  transparent header
│ ~~~~~~~~~~~~~~~~~~~ smoke (WebGL, cursor-reactive) ~~~~~~~~~~~~~~~~ │
│              ( • Review bot for infrastructure pull requests )     │  frosted badge
│                  Catch risky infra before it merges                │  74 px, word reveal
│        Redline reads the changed lines of every pull request …     │  15 px, 65 % white
│               [Sign in with GitHub]   [See a review]               │  glow buttons
│         Scroll down ──────── (mouse) ──────── to see a review       │
│      Terraform    Actions    Dockerfile    Secrets    Python       │  tools strip
├────────────────────────────────────────────────────────────────────┤
│                         ( ○ A real review )                         │
│                      Comments where it matters                      │  fading title
│   ┌──────────────────────────────────────────────────────────────┐ │
│   │ infra/storage.tf diff + inline Redline comment (Critical)     │ │  ReviewCard
│   │ (        Open the full review ↗        )   frosted bar        │ │
│   └──────────────────────────────────────────────────────────────┘ │
├────────────────────────────────────────────────────────────────────┤
│                          ( ○ How it works )                         │
│                        Three steps, no setup                        │
│        ┌ 1  Open a pull request ─────────────────────────────┐      │  StepCards
│        ┌ 2  Rules check the diff ────────────────────────────┐      │
│        ┌ 3  Comments and a summary ──────────────────────────┐      │
├────────────────────────────────────────────────────────────────────┤
│                           ( ○ Coverage )                            │
│                     What Redline checks today                       │
│      five cards: rule family, rule count, two example rule IDs      │
├────────────────────────────────────────────────────────────────────┤
│       Ready when your next pull request is. [Sign in with GitHub]    │  closing CTA over smoke
│   footer: private project · source on GitHub · Apache-2.0 license    │
└────────────────────────────────────────────────────────────────────┘
```

Phone (below 768 px): burger menu, headline 44 px, buttons full width and stacked, still smoke image, cards full width with 20 px side padding.

### Overview (`/app`)

```
┌ sidebar 248 px ┬──────────────────────── ( org Shayan-Bhowmik ▾ )  ◯ ┐
│ ▬ Redline      │ Overview                                   fading    │
│ ▣ Overview     │ Last 7 days across 3 repositories                    │
│   Repositories │ [Reviews] [Findings] [Critical open] [Repos on]      │  StatTiles
│   Reviews      │ ┌ Findings by severity (7d|30d) ┐ ┌ Latest reviews ┐ │
│   Analytics    │ │ stacked bars                   │ │ 5 rows → detail│ │
│                │ └────────────────────────────────┘ └────────────────┘ │
└────────────────┴────────────────────────────────────────────────────────┘
```

### Repositories (`/app/repos`, settings drawer `?repo=ID`)

Panel with a table: name, on/off switch, preset, last review, findings 7d, your role. A row opens the settings drawer (frosted, slides from the right; Back closes it). Empty state explains how to install the GitHub App.

### Review history (`/app/reviews`)

FilterBar (repository, PR, status) in pills, a table (PR, commit SHA in mono, run, status, severity chips, time), and a "Load more" glow button at the end.

### Review detail (`/app/reviews/ID`)

Header: repository, PR link, commit, run, status, duration, "Rerun" glow button (admins only; shows queued, then refreshes). Left: findings grouped by file as FindingCards styled like the landing ReviewCard; each has its own link (`#finding-ID`). Right on desktop: summary counts and the settings used. On phones the summary moves above the list.

### Analytics (`/app/analytics`)

Segmented control (7 days, 30 days) and three panels: findings by severity per day, reviews per day, top rules.

### Sign-in callback (`/auth/callback`)

Smoke background (still image), centered frosted card: "Signing you in". Shows the WakingState if the API is slow, and a clear error with "Try again" if the code expired.

## 10. Accessibility and quality bar

- WCAG 2.2 AA. Contrast as in section 4. A visible 2 px accent focus ring with 2 px offset on every control. Full keyboard use, a skip link, landmarks, one h1 per page.
- Touch targets at least 44 × 44 px.
- Never color alone for severity, status or chart series.
- Reduced motion honored (section 7); the still smoke image replaces the canvas.
- Every data view has loading, empty, error and waking states.
- Static export only; the shader chunk loads lazily and only on the landing and sign-in pages.
- Before each UI ticket is reported: screenshots at 1440 and 375 px and a console with no errors (CLAUDE.md).

## 11. Owner decisions (2026-12-15)

1. Direction approved as a whole, as shown in the mockup images.
2. Accent: red `#FF3B4E`, used sparingly (logo slash, badge dot, active nav marker, focus ring, selected finding) on a black and white base.
3. Smoke: white.
4. PRD 10.3 "geometric depth" is read as "depth from light and blur"; the PRD text is unchanged.
