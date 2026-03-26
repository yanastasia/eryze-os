# External Project Status

Updated: 2026-03-26

This document keeps non-EryzeOS sibling repos visible to the team agents working from EryzeOS.

## KidsGo World

- Path: `/Users/anastasia/Projects/Github/KidsGo/kidsgo-world`
- Remote: `https://github.com/yanastasia/kidsgo-world.git`
- Branch: `main`
- Status: `In progress`
- Stage: `Development`
- Awaiting feedback: `No`
- Priority: `High`
- Operator focus: Stabilize the manual-first pilot baseline and confirm the Neon-backed operator path before piling on more ingestion work.
- Summary: Pilot-oriented React/Vite app on main with Neon Auth and Neon Data API as the active browser contract. README and pilot architecture are clear, but the repo is in the middle of a large dirty refactor touching admin, ingestion, docs, migrations, and testing setup.

### Stack

- Vite + React
- TypeScript strict mode
- Tailwind CSS
- Neon Auth + Neon Data API
- Vitest + pnpm-based local workflow

### Repo State

- Branch: main
- Working tree: 106 modified or untracked paths
- README and pilot architecture explicitly default the product to a manual-first curated model
- Neon migrations and compatibility shims for dormant Supabase paths are both present on disk

### Risks

- A large in-flight refactor on main raises the chance that the documented pilot shape and the actual runtime drift apart.
- Neon, RLS, admin UX, and ingestion changes appear to be moving together, which can blur the current pilot baseline.
- The backlog still flags testing debt and schema work, so operator confidence should come from validation, not just architecture docs.

### Blockers

- The current main branch is heavily dirty, so there is no clean pilot checkpoint yet.
- Pilot readiness still depends on validating Neon environment values and the manual parent, organizer, and admin flows in the current build.

### Next Actions

- Checkpoint the current main-branch refactor into a clean branch or commit boundary.
- Run pnpm typecheck, build, and test in kidsgo-world and fix any regressions before more feature work.
- Validate manual-first pilot flows and Neon-backed admin paths with real environment values.

## Livrea

- Path: `/Users/anastasia/Projects/Github/livrea`
- Remote: `origin not configured`
- Branch: `master`
- Status: `In progress`
- Stage: `Development`
- Awaiting feedback: `No`
- Priority: `High`
- Operator focus: Turn the current dirty master snapshot into a reproducible checkpoint and prove the real-device path.
- Summary: Active mobile/server product in a heavy in-flight state. The repo is dirty on master, has substantial uncommitted structural changes, and its strongest current source of truth lives in the PRD/backlog/deployment docs rather than a top-level README.

### Stack

- Expo 55 / React Native 0.83
- React Navigation
- Express 5 backend
- better-sqlite3 plus PostgreSQL migration tooling
- EAS build + Oracle/Neon deployment docs

### Repo State

- Branch: master
- Working tree: 18 modified or untracked paths
- Docs include lean PRD, founder backlog, and Oracle/Neon/EAS deploy runbook
- App surface includes auth, feed, logging, focus, profile, and BOOX sync flows

### Risks

- The dirty working tree on master makes current state easy to lose or misread until branch hygiene is tightened.
- Real-device and BOOX export validation still appears to be an active milestone rather than a completed one.
- Setup clarity is weaker than Pautalia because the most useful status lives across docs and code instead of a single root readme.

### Blockers

- The current master branch is too dirty to treat as a reliable automation baseline.
- Real-device API behavior and BOOX flows still need proof in the current build, not just documentation.

### Next Actions

- Stabilize the current working tree into a named branch or documented checkpoint.
- Verify the Expo app against the current API base URL and backend on a real device.
- Use the deployment runbook to close the loop on Oracle/Neon/EAS setup and BOOX import fixtures.

## Pautalia

- Path: `/Users/anastasia/Projects/Github/pautalia`
- Remote: `https://github.com/yanastasia/pautalia.git`
- Branch: `main`
- Status: `In progress`
- Stage: `Testing`
- Awaiting feedback: `Yes`
- Priority: `Medium`
- Operator focus: Validate the production environment and database-backed lead flow before calling Pautalia release-ready, while waiting on client feedback.
- Summary: Clean web repo on main. Next.js 15 App Router frontend is in place, API surface is standardized under /api/pautalia/*, and deployment shape is already documented for Render.

### Stack

- Next.js 15 App Router
- TypeScript strict mode
- Tailwind CSS 4
- Prisma 6
- PostgreSQL / Supabase-compatible DATABASE_URL

### Repo State

- Branch: main
- Working tree: clean
- Inventory defaults to static curated data in src/data/site.ts
- Render blueprint exists via render.yaml

### Risks

- Production readiness still depends on validating DATABASE_URL and NEXT_PUBLIC_SITE_URL in the real deploy target.
- Lead and analytics flows need end-to-end smoke testing against the database before calling the runtime stable.
- The future switch from static to database-backed public inventory should stay explicit, not accidental.

### Blockers

- The production Render environment has not been fully validated yet.
- Lead capture and analytics writes still need a live database smoke test.

### Next Actions

- Smoke-test POST /api/pautalia/leads and /api/pautalia/events against the target database.
- Confirm build and runtime env vars on Render before wider stakeholder review.
- Document whether inventory remains static-only for the next release window.
