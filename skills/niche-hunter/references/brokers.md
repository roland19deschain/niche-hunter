# Monid and Treg access

Monid and Treg are access routes inside the selected platform sections. They share the hunt modes, date filters, report structure and evidence limits. Existing login flows and normalized imports remain available. Configured free Monid routes can run alongside native collection or a supplied import.

## Setup by client

- **Monid** offers a renewable free allowance of 50 calls per hour and 200 per day across TikTok, Reddit and YouTube. Create a key in the [Monid dashboard](https://app.monid.ai/). Niche Hunter defaults to **20 data calls per run**, split across available selected platforms. It checks the price and schema of zero-priced `/free/` endpoints and tracks these metadata requests and polls separately. [Free Social API](https://monid.ai/lp/free-social-api) · [API reference](https://docs.monid.ai/api/run.html)
- **Treg** offers metered catalog access with a one-time starter credit. Sign up and create a token at [Treg](https://treg.to/). Once wallet use is authorized during setup, Niche Hunter defaults to **50 US cents per run**, or USD 0.50. This is 10% of Treg's standard USD 5 daily team spending ceiling. This amount comes from the wallet balance. An explicit provider list can restrict which selected platforms use it. [Treg catalog](https://treg.to/catalog) · [Treg usage and billing](https://treg.to/support)
- **Claude Desktop:** enter **Monid API key** or **Treg API key** in the Niche Hunter extension's sensitive settings fields. Enable Monid Reddit or YouTube only when the intended research, AI processing, retention and deletion handling are permitted. For YouTube, verify that the delivery is compatible with the [YouTube API developer policies](https://developers.google.com/youtube/terms/developer-policies). Enable Treg for permitted upstream routes. Reopen the session if required. Call status with the same provider selection, topic, region, Treg budget, provider restrictions and exact targets as collection. Do not request keys in chat.
- **Codex and Claude Code:** give the caller the corresponding signup link and ask them to run the setup command in their own terminal. For text-only clients without local helper access, use authorized native tools or existing normalized imports.

```bash
python3 skills/niche-hunter/scripts/brokers.py setup monid
python3 skills/niche-hunter/scripts/brokers.py setup treg
python3 skills/niche-hunter/scripts/brokers.py status
```

Setup prompts use hidden key entry and write owner-only settings in the Niche Hunter config directory, outside Git. Use `--replace` to rotate a key, `--update-approvals` to change route permissions without re-entering the key, or `--remove` to clear the local settings. Never pass a key as an argument or in a prompt. Status checks configuration, without live authentication or quota calls. If the caller prefers zero setup, offer the public providers already available without a key. If a selected provider has no usable route, offer its alternatives or ask the caller to confirm excluding it.

## Platform coverage

| Platform | Monid | Treg |
| --- | --- | --- |
| TikTok | Keyword video sample and dated comments from distinct videos. Without a topic, the data-call allowance determines how many catalog seeds are sampled. | TikHub Creator Search Insights topic snapshot for broad runs, or keyword suggestions for a chosen topic. |
| Reddit | Topic search or subreddit listing, followed by comments in distinct threads within the allowance. Exact thread/comment targets continue to use the official route or a permitted normalized import. | Existing official or import route. |
| YouTube | When permitted, search videos and sample dated comments. Search results cannot establish what people searched for. | SerpApi Google Trends YouTube Search Top/Rising. In Desktop, this can supply query inputs to the official YouTube Data API when direct SerpApi is unavailable. CLI can combine the Treg Trends sample with a normalized native YouTube import. |
| Google Trends | Existing RSS and native CSV routes. | SerpApi Google Trends Web Search Top/Rising for a topic. This scope stays separate from YouTube Search and RSS. |
| X | Existing official or import route. | GetXAPI. Topic search with cursor pagination, date-filtered locally, or a current trend snapshot when no topic is given. |
| Instagram | Existing official or import route. | AnyAPI. Keyword Reels pages. The API does not filter for recency, so dated matches are filtered locally. Its mixed-platform view counter is excluded. |
| LinkedIn | Existing official or import route. | AnyAPI. Public topic-search pages, date-filtered locally. |
| Meta Ad Library | Existing official or import route. | Adyntel. One keyword and country. If the delivery date is missing, retain the ad as current creative context with unknown start date. |

Explicit X account targets, Instagram hashtag/account targets, and LinkedIn organization targets continue to use the matching native route. Broker routes cannot turn a relevance-ranked sample into an exhaustive interval or regional dataset. Record the seeds and actual returned dates. Preserve native counts, broker count methodology and metric observation timing. For unverified keys, source formats or access, report the gap.

## Run controls and reporting

- **Monid data calls per run** and **Treg budget per run (US cents)** are editable whole-number settings in Claude Desktop. Both defaults use 10% of their documented daily reference value, rounded upward in calls or cents. Omit overrides to use the defaults, or the user's saved Desktop values. A zero limit disables that broker for the run.
- Direct preflight and collection accept `--monid-calls`, `--without-monid`, `--treg-budget-usd`, and `--treg-providers`. Desktop uses `monid_calls`, `without_monid`, `treg_budget_usd` (a decimal USD string), and `treg_providers` (an array). Pass matching values to preflight and collection. Use `--treg-budget-usd 0` for a run without Treg wallet spending.
- Local native helpers keep their existing attempt budget. Treg first reserves one call per selected route as the wallet cap permits, then shares the remaining budget among routes with pagination. It stops additional pages when the record limit is met or a page adds no new evidence, and reconciles the actual wallet receipts. Route ceilings may exceed the advertised starting price. No retry or paid Monid fallback occurs on quota exhaustion. A missing or unexpected Treg receipt stops further Treg calls and marks the charge as uncertain.
- A one-key free TikTok run can start with `research.py collect --providers tiktok --topic TOPIC --out RUN_DIRECTORY` after preflight. If TokConnect is also available on the direct route, pass its normalized envelope using `--import-file` to combine both acquisitions.
- Keep one section per platform. Use native IDs and canonical links to count repeated content once, retaining which routes observed it and any separate measurements. A second delivery of the same post is not independent evidence. Include concise per-route scope gaps and the actual wallet/attempt summary. Use matching observation types and comparable windows when describing change.
- For a separate Google Search keyword validation, the caller can request a one-keyword, one-market SE Ranking lookup through approved Treg access. On Desktop use `niche_hunter_treg_keyword`. Locally use `brokers.py keyword --keyword KEYWORD --country COUNTRY`. Both use the configured default cap unless the caller overrides it. Keep search volume, CPC and competition in their own estimate context, distinct from [Semrush](semrush.md), and present this check in the chat addendum.
