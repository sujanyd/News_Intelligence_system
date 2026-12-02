# DRAFT — Parallax Privacy Policy, Terms of Service, AI Limitations & Publisher Rights

> **[!WARNING] DRAFT REQUIRING OWNER & LEGAL REVIEW**  
> These documents are engineering drafts prepared for pre-production readiness. They **do not** constitute legal advice and **must be reviewed, customized with your legal entity/contact details, and approved by the project owner (and legal counsel where applicable)** before public launch.

---

## 1. Draft Privacy Policy
- **Data Minimization:** Parallax collects only the minimum personal data needed to provide authenticated workspaces: email address, display name, Argon2id password hash (or verified Google subject ID & avatar URL if Google OAuth is enabled), login session IP/user-agent metadata, and user-created bookmarks, collections, private notes, preferences, and feedback.
- **Private Research Isolation:** User bookmarks, collections, and private notes are isolated per account. Administrators do **not** have workspace UI access to read users' private research notes or authentication credentials.
- **No Sale of Personal Data & Public Analytics:** Personal information is never sold or exposed in public analytics.
- **User Rights (DPDP Act 2023 India / GDPR-aligned):**
  - **Access & Portability:** Authenticated users may export all personal workspace data as JSON at any time via `Workspace → Profile & Privacy → Export My Data` (`GET /api/v1/workspace/export`).
  - **Correction:** Users may update their display name and preferences directly in their workspace.
  - **Erasure / Account Deletion:** Users may permanently delete their account and cascading personal workspace records via `Workspace → Profile & Privacy → Permanently Delete Account` (`DELETE /api/v1/workspace/account`).
- **Cookies:** Parallax uses strictly necessary security cookies (`parallax_refresh_token` HttpOnly session cookie and `parallax_csrf_token` CSRF protection cookie) and browser `localStorage` for theme preference (`news-intelligence-theme`). No third-party advertising trackers are used.
- **Data Retention:** Active user data is retained while the account remains active; expired/revoked sessions and reset tokens should be periodically pruned (recommended 30–90 days); administrative audit logs are retained for security accountability (recommended 12 months).
- **Contact / Grievance Officer (Owner to Fill In):** `[Insert Owner Name / Contact Email / Grievance Officer Details]`

---

## 2. Draft Terms of Service
- Parallax is an analytical news intelligence tool for comparing multi-publisher coverage.
- Users agree not to abuse APIs, bypass rate limits, scrape private endpoints, upload malicious URLs, or attempt unauthorized access to other users' accounts or administrative systems.
- Accounts may be suspended for abuse or security violations.

---

## 3. AI Limitations & News Analysis Methodology Disclaimer
- **Tone is not Bias:** Automated tone/sentiment metrics describe emotional valence and language polarity — negative tone on a crisis or conflict report is **not** proof of publisher bias.
- **Political Presentation Signals are not Publisher Ideology:** Detected political entities, issue frames, and quotes reflect textual presentation within specific articles — they do **not** establish a publisher's overall ideological stance.
- **AI-Generated-Text Likelihood is Probabilistic:** AI-likelihood scores are heuristic/statistical indicators and **must never be treated as conclusive proof** of AI authorship.
- **Evidence Grounding:** Comparisons and reports cite specific article headlines, excerpts, and source URLs so readers can verify every claim directly against original reporting.
- **Temporal Distinction:** Parallax explicitly distinguishes between `published_at` (publisher timestamp), `retrieved_at` (ingestion time), and `event_time` (estimated time of the underlying real-world event).

---

## 4. Publisher Attribution, Licensing & Content Removal Policy
- **Attribution:** Parallax preserves original publisher names, canonical article URLs, and direct outbound links to every source article.
- **Respect for Paywalls & Licensing:** Parallax ingests only publicly syndicated RSS metadata/excerpts and does **not** bypass paywalls or assume RSS availability grants full-text republication rights.
- **Content Correction & Removal Requests:** Publishers or copyright holders requesting attribution corrections, excerpt removal, or source delisting may submit a request via the platform's **Publisher Content Removal Request** feedback category or contact `[Insert Legal/Editorial Takedown Email]`. Verified requests will be triaged and resolved promptly in the Admin Portal with an immutable audit record.
