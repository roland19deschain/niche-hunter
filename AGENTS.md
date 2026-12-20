# NicheHunter

## Project status

- Product version: 0.17.0 (December 21, 2026), a shared plugin with GitHub-backed marketplaces for Codex and Claude Code and a separate local MCPB and companion skill ZIP for Claude Desktop on Apple silicon. The canonical skill stays at `skills/niche-hunter/`. See development-plan sections 30–48 for Desktop behavior, the owner-reported first YouTube run and provider coverage.
- Version 0.3.0 includes selected-provider preflight, removal of the TikTok terms-link prerequisite, compact provider-first reporting and matching Markdown/PDF exports. Version 0.4.1 replaces the old palette with shared charcoal surfaces, light text, gray labels and blue/cyan/teal accents. Ordinary chat canvas styling remains client-controlled. 0.3.0 publication evidence belongs in development-plan section 23; 0.4.0 publication evidence belongs in section 26; the 0.4.1 theme revision and publication evidence belong in section 27.
- Version 0.4.0 access revision: owner-supplied TokConnect API keys are supported through `references/access.md` and user-operated `scripts/setup_access.py`. The setup command alone handles a key, with hidden entry and private client settings; it performs no network calls. Codex setup requires Python 3.11+ for safe TOML parsing; Claude Code setup and research remain Python 3.10+. Native Claude connector headers have separate limited-beta availability. See development-plan sections 25–26; do not require a key recipient's provider account or change real client settings while testing. The user will update installed Codex/Claude plugins manually.
- Runtime: Python 3.10+ standard library with IANA time-zone data for collection/normalization; PDF export uses ReportLab or a native client-produced PDF. The helper collects public OpenAI Signals, validates permitted normalized Reddit/TikTok/YouTube imports, handles dates and source-ID deduplication, and renders reports with calling-agent analysis. Version 0.2.0 adds bundled TokConnect MCP declarations, explicit setup, and `scripts/tiktok.py` for offline normalization of caller-collected TikTok search responses. Version 0.2.1 accepts client-namespaced tool names and adds Claude Code first-run readiness guidance. No authenticated Reddit/TikTok connection has been validated. The `.gitignore` template does not mean this project is an iOS app.
- Version 0.17.0 adds optional Pinterest in both hunt modes and metric explanations across all twelve providers. Read development-plan section 48. Keep sample size, unique observations, units, comparison bases, chart domains and coverage consistent across output formats. Never treat a repeated delivery as a second independent signal.
- On first setup, briefly explain the [account options](./docs/registration-guide.md) in the caller's language. Group the four public sources, native credentials, optional brokers and Semrush. Check existing access first and give only relevant setup steps and signup links. Never request a secret in chat. First setup does not authorize spending.
- Pinterest Trends uses an externally issued OAuth token through `scripts/brokers.py setup pinterest` in the skill directory or a private Desktop field. Require the documented rights for analysis and local storage. Check separate Treg and paid Monid Pinterest permissions. The defaults are three lists, three pin searches per approved service and a one-cent Monid planning allowance. Setting both wallet budgets to zero disables paid broker calls. See [Pinterest controls](./skills/niche-hunter/references/brokers.md#pinterest).
- Version 0.16.0 adds Monid and Treg alongside native access. See [the broker reference](./skills/niche-hunter/references/brokers.md) and the development plan. Free Monid social endpoints are allowlisted and inspected for zero pricing. The shared per-run defaults are 20 Monid data calls and 50 US cents in approved Treg wallet spending. Claude Desktop allows both values to be saved and edited.
- Canonical project context and handoff: [docs/development-plan.md](./docs/development-plan.md). It consolidates the earlier design and access investigations, distinguishing dated observations, documented capabilities, supplier claims, and open decisions. Start with its handoff snapshot and next-agent checklist.
- Version 0.9.0 adds credential-free App Store and Google Trends routes in CLI and Claude Desktop. The skill confirms their separate scopes every run. See development-plan section 36 for Tier 1 defaults and data semantics.
- The 0.12.0 Reddit route accepts an approved Data API OAuth access token and User-Agent in a private CLI file or Claude Desktop settings. It uses one post request and an optional thread request in both hunt modes. See development-plan section 41 for approval, storage, and live validation requirements. Normalized imports remain supported.
- The 0.14.0 Desktop extension accepts nonnegative whole-number allowances with no fixed upper bound. All four defaults are 5. Its plan follows the saved settings, with independent YouTube search and comment budgets. Direct helpers retain their ten-attempt default. See development-plan section 43.
- The 0.13.0 Semrush check uses the official connector or the shared Keyword Metrics adapter with a private, approved v4 API key. The free route is a manual browser check. Keep its keyword metrics in the conversation and out of saved research artifacts. See development-plan section 42.
- The user selected a free pilot and has prepared a TokConnect account for Claude Code onboarding. The plugin is installed in Claude Code; the tested OAuth login failed with `client_uri: Invalid URL` before browser consent. Client authorization, free allowance, permitted storage and live response validation remain pending; no Reddit account/access is configured. The current request defines the authorized work; the plan itself does not authorize account creation, service integrations, advertising experiments, paid purchases, or regular data collection.

## YouTube provider (0.5.0)

- Version 0.5.0 includes provider `youtube` in the default set, implemented by `scripts/youtube.py` plus offline `youtube_trends.py`; read `skills/niche-hunter/references/youtube.md` and development-plan section 28. Publication evidence belongs in development-plan section 29; do not claim live provider validation from release checks.
- Pipeline: Google Trends **YouTube Search Top/Rising** (optional SerpApi or native CSV) → relevant videos, including older context → comments originally published within the requested window → current-like ordering within the fetched sample → separate compact YouTube report section. Preserve independent Trends scales, Breakout bounds, component windows and query/video/comment links. Never claim exact search counts, historical likes or a global top.
- The live YouTube collector is the explicit credential-handling/network exception: user-operated hidden setup stores private Google/SerpApi keys outside Git/plugin settings; only that collector reads them. Offline normalization and `research.py` do not. `youtube.py status` shows presence only. No real settings, credentials or authenticated requests have been used in implementation tests. Native cloud chat needs a supported export/tool fallback if local Python is unavailable.
- Allocate all providers' attempts before collection; reserve two for live Signals. API data must be refreshed/deleted within the applicable 30-day period; expired video/comment imports are rejected but no files are automatically purged. Additional-analytics approval, actual account allowances and live schema/metric validation remain acceptance work.

## Goal

Create a reusable process/skill for discovering niches for small digital products and refining existing products. The primary decision is `distribution channel → reachable market/audience and need → product or product change`. Follow the Distribution First principle:

`Channel + audience → problems and desires → demand and competitor validation → economic hypothesis → minimal experiment → MVP`.

Research should produce testable, narrowly scoped product hypotheses with primary sources, suitable acquisition channels, and a validation plan. Support exploration through existing search demand and through discovery/content, using paid and organic channels. The caller selects the target product and audience.

Distinguish topic popularity, actual need, willingness to pay, distribution viability, and validated product economics. Publicly available signals help select hypotheses; profitability and product-market fit require real tests.

## Implementation direction

The shared skill and helper implement the collection/reporting slice; semantic analysis is performed by the calling agent. The broader design is:

`research orchestrator → source adapters → observations → topic clustering → trend analyzer → problem extractor → opportunity generator → report`.

- The iteration targets Reddit, TikTok, ChatGPT through OpenAI Signals, and YouTube. Follow [the development plan](./docs/development-plan.md), add adapters in stages as access is validated, and explicitly report unavailable sources and actual coverage. The TikTok v1 search route uses client-managed TokConnect tools and `skills/niche-hunter/scripts/tiktok.py`; see the skill's `references/tiktok.md`. TokConnect normalization reads existing captures without provider credentials; the separate user-invoked setup command handles a key only for private client configuration. Keep both client connection manifests credential-free and synchronized in endpoint/transport semantics.
- Explicitly describe each adapter's capabilities: authorization, API/import, fields and units, geography, historical depth, pagination, limits, and permitted storage.
- Separate original observations and permitted raw snapshots from derived metrics and LLM conclusions. Preserve run parameters and provenance for reproducibility.
- A skill, CLI, MCP, and continuously running collector are different execution methods; choose based on the task rather than assuming a background process exists.

## Data reliability

- Link every material claim to evidence: source, URL/ID, original text or summary, publication time, metric observation time and retrieval time, extraction method, quality, and limitations.
- Distinguish `observed fact`, `estimate`, `inference`, `hypothesis`, and `test needed`. Clearly label demonstration fixtures and synthetic scenarios.
- Store missing metrics as `null`/`unknown` with a reason. Explicitly label source unavailability (`unconfigured`, `auth_required`, `not_supported`, `rate_limited`, `unavailable`); reflect incomplete collection in coverage.
- Compare only compatible measurements. A popularity index, views, engagement, and search volume have different meanings.
- Deduplicate records, reposts, and cross-posts; account for spam, small samples, seasonality, platform biases, and isolated viral spikes. High confidence requires independent observations.
- Do not replace unknown values with averages in rankings. Store score, confidence, evidence count, and missing data separately; ranking weights are a configurable hypothesis.
- Do not infer actual CPA/CAC/ROAS/LTV from likes, views, cheap clicks, or the presence of competitor ads. Label economic scenarios as assumptions with explicit funnel stages, costs, and time periods.

## Dates and coverage

- Parameterize sources, topics/categories, region, language, dates, time zone, limits, and baseline. Do not assign geography unless the source supports it.
- Use an explicit `[start_at, end_at)` interval and UTC normalization while preserving the source time zone. For TikTok, the default reference window is the last seven complete calendar days in the selected time zone.
- Show the requested window separately from actual coverage, gaps, and sampling limitations. For comparison, choose a comparable preceding, non-overlapping interval of the same duration.
- Current counters on old content do not reconstruct historical values. History requires an available time series or saved observations.
- Do not sum overlapping rolling windows or present them as daily volumes. Show absolute and relative growth; a zero or small baseline requires separate handling.

## Source-specific considerations

- Reddit: look for recurring problems, workarounds, requests for solutions, and shortcomings of alternatives. One popular thread does not establish market growth; keyword heuristics do not replace analysis.
- TikTok: distinguish search queries, recommended keywords, topic groups, hashtags, videos, sounds, and comments. `typed_search` and `topic_group` are not interchangeable.
- The development plan records TikTok Business Discovery, Creator Search Insights, TokConnect, Creative Center, and Research API findings. Verify their current capabilities and access requirements before integration.
- The availability of trending keywords or video search does not establish access to historical user search volumes. When those data are absent, label the result as `content_trends` or `keyword_recommendations`.
- Treat third-party provider metrics as provider claims until the schema, sample responses, units, freshness, and coverage have been verified and compared against the primary source. Record data quality, confidence, and limitations.

## Source access

- Before integration, verify current official documentation, scopes, pricing, limits, geography, and terms of use/storage. A UI link does not prove an API exists.
- Use permitted APIs, tools, or manual CSV/JSON import. Respect authorization and platform restrictions; when access is unavailable, explicitly state the reason and an available verification method. Do not require a terms URL or storage declaration for caller-directed local TikTok processing.
- Do not store secrets in the repository or logs. Minimize personal data and copying of others' content; account for deletion and permitted retention periods.

## Expected research output

- Main artifacts: `report.md`, `report.pdf` and detailed `results.json`; analysis input `analysis.json`, public Signals ZIP under the run's `raw/`, and optional permitted normalized imports. Local runs belong in ignored `.nichehunter/runs/`; do not commit third-party exports by default.
- The initial report is compact: each selected provider's data table, short channel/need conclusion and up to two useful next steps. Add an overall comparison only for multiple selected providers and show zero to three brief channel → problem → product combinations. Retain full coverage, provenance, comparisons, confidence and product reasoning in JSON; expand them only on request.
- For each product hypothesis, specify the audience, narrow task, value proposition, concrete channel entry point and acquisition path, monetization, minimal MVP, risks, and a measurable experiment with success/stop criteria. Keep this detailed assessment in JSON, separate demand/channel evidence and connect refinement recommendations to the existing product. The short report displays at most three supported combinations with a two-sentence solution description; fewer or none is valid.

## Working in the repository

- Write committed documentation, skill content, code, and examples in English. Match the caller's language in conversation and generated research reports; preserve technical identifiers in their original form.
- Maintain [docs/development-plan.md](./docs/development-plan.md) in English, including all future updates. Its provider roadmap describes future candidates separately from the MVP.
- Keep the portable skill package in English with neutral examples: no personal paths, workstation tools, regional time-zone examples, fixed country/language presets, or locale-specific topic aliases. Time zone, region, and requested language remain configurable inputs; UTC is the disclosed time-zone fallback. Seed-language metadata describes the catalog, not a default target market.
- Make small changes scoped to the current task while preserving others' work. As implementation is added, update the actual structure and run/verification commands here.
- Work in `develop`. Promote a tested commit to stable `master` for release; do not synchronize unfinished work automatically. Keep plugin versions in both client manifests equal, record changes in `CHANGELOG.md`, and tag releases as `MAJOR.MINOR.PATCH`. Follow [docs/releasing.md](./docs/releasing.md). Release versions are independent of the research JSON schema version.
- Repository commands use standard Python and Git tooling. Apply any additional shell policy from the calling environment without requiring a maintainer-specific tool or configuration file.
- Do not run Xcode builds or SwiftPM package builds unless the user explicitly requests them.
- Before normal research, configure every selected provider (seven defaults plus explicit optional providers). Reuse existing access; explicitly request missing configuration and wait. Exclusions are applied before setup/collection. A public no-credential route is ready without an unnecessary login; unknown providers are resolved before running. `preflight` is a zero-research-call check; `collect --diagnostic` is only an explicit maintenance mode.
- PDF setup: `python3 -m pip install -r skills/niche-hunter/requirements-pdf.txt`. Development PDF verification additionally uses `pypdf`. Verify with `python3 -m unittest discover -s tests -v`. With Desktop build requirements installed, also run `python3 -m unittest desktop.test_server -v`. Collect with `python3 skills/niche-hunter/scripts/research.py collect --out .nichehunter/runs/NEW_RUN`. Finalize calling-agent analysis with `python3 skills/niche-hunter/scripts/research.py finalize --run RUN_DIR --analysis RUN_DIR/analysis.json`. Use a fresh output directory. See the skill's references for the v0.1 import/analysis contracts.
- Tests use synthetic fixtures; do not present them as authenticated integration or metric-accuracy verification. Collection/normalization uses no external Python packages; PDF export uses the declared ReportLab and emoji dependencies and bundled OFL fonts (or an inspected native client PDF). The host skill-creator validator separately requires PyYAML in its own environment.
- TikTok capture normalization: `python3 skills/niche-hunter/scripts/tiktok.py --input CAPTURE_JSON --out NEW_IMPORT_JSON`, then pass that file to `research.py collect --import-file`. Verified free allowance, actual retrieval/measurement times, and semantic topic selection belong to the caller; normalization does not establish metric accuracy. TikTok rights metadata is optional and never a local-processing gate. No-account/connection failures are supported without fabricated credentials.
- Release checks: `python3 scripts/release.py check` and `python3 scripts/release.py build --out dist`. CI tests Python 3.10/3.14; tag-triggered Release checks the tag/version and stable ancestry, reruns tests, then publishes GitHub notes/ZIP/checksums. Branch protection is a separate GitHub setting. Verify actual publication and downloaded assets, not just a successful tag push.

Next integration work must establish permitted source access, metric/window semantics and free quotas. Keep credentials in client facilities or private collector settings. The live broker module reads the selected Pinterest, Monid and Treg private settings and sends keys only to fixed service hosts. Offline normalization and report finalization read no credentials. Follow the development plan's updated handoff checklist and preserve historical evidence dates.
