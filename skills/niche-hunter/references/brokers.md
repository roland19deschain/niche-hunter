# Monid and Treg access

Monid and Treg are access routes inside the selected platform sections. They share the hunt modes, date filters, report structure and evidence limits. Existing login flows and normalized imports remain available. Configured free Monid routes can run alongside native collection or a supplied import.

## Setup by client

- **Monid** offers a renewable free allowance for public TikTok, Reddit and YouTube data. Create a key in the [Monid dashboard](https://app.monid.ai/). The advertised allowance is shared across the three platforms at 50 calls per hour and 200 per day. Niche Hunter caps each selected Monid route at six requests including metadata checks, and calls only inspected zero-priced `/free/` endpoints. [Free Social API](https://monid.ai/lp/free-social-api) · [API reference](https://docs.monid.ai/api/run.html)
- **Treg** offers metered catalog access with a one-time starter credit. Sign up and create a token at [Treg](https://treg.to/). Saving the key does not authorize wallet spending. Use Treg only when the caller approves a USD budget for the current run. An explicit provider list can restrict which selected platforms use that budget. [Treg catalog](https://treg.to/catalog) · [Treg usage and billing](https://treg.to/support)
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
| TikTok | Keyword video sample and dated comments on up to two videos. Without a topic use two catalog seeds. | TikHub Creator Search Insights topic snapshot for broad runs, or keyword suggestions for a chosen topic. |
| Reddit | Topic search or subreddit listing, followed by comments in up to two threads. Exact thread/comment targets continue to use the official route or a permitted normalized import. | Existing official or import route. |
| YouTube | When permitted, search videos and sample dated comments. Search results cannot establish what people searched for. | SerpApi Google Trends YouTube Search Top/Rising. In Desktop, this can supply query inputs to the official YouTube Data API when direct SerpApi is unavailable. CLI can combine the Treg Trends sample with a normalized native YouTube import. |
| Google Trends | Existing RSS and native CSV routes. | SerpApi Google Trends Web Search Top/Rising for a topic. This scope stays separate from YouTube Search and RSS. |
| X | Existing official or import route. | GetXAPI. One topic-search page, date-filtered locally, or a current trend snapshot when no topic is given. |
| Instagram | Existing official or import route. | AnyAPI. One keyword Reels page. The API does not filter for recency, so dated matches are filtered locally. Its mixed-platform view counter is excluded. |
| LinkedIn | Existing official or import route. | AnyAPI. One public topic-search page, date-filtered locally. |
| Meta Ad Library | Existing official or import route. | Adyntel. One keyword and country. If the delivery date is missing, retain the ad as current creative context with unknown start date. |

Explicit X account targets, Instagram hashtag/account targets, and LinkedIn organization targets continue to use the matching native route. Broker routes cannot turn a relevance-ranked sample into an exhaustive interval or regional dataset. Record the seeds and actual returned dates. Preserve native counts, broker count methodology and metric observation timing. For unverified keys, source formats or access, report the gap.

## Run controls and reporting

- Direct preflight and collection both accept `--without-monid`, `--treg-budget-usd`, and `--treg-providers`. The matching Desktop arguments are `without_monid`, `treg_budget_usd` (a decimal USD string) and `treg_providers` (an array). Omit the budget for free collection. Confirm the Treg amount and platforms before passing a nonzero budget. Treg starter-credit use also requires that confirmation.
- Local native helpers keep their existing attempt budget. Broker requests have separate bounded ceilings. Treg makes at most one call per enabled provider and sends the route ceiling to Treg. The total is reconciled from wallet charge receipts. The route ceiling may exceed the advertised starting price. No retry or paid Monid fallback occurs on quota exhaustion. A missing or unexpected Treg receipt stops further Treg calls and marks the charge as uncertain.
- A one-key free TikTok run can start with `research.py collect --providers tiktok --topic TOPIC --out RUN_DIRECTORY` after preflight. If TokConnect is also available on the direct route, pass its normalized envelope using `--import-file` to combine both acquisitions.
- Keep one section per platform. Use native IDs and canonical links to count repeated content once, retaining which routes observed it and any separate measurements. A second delivery of the same post is not independent evidence. Include concise per-route scope gaps and the actual wallet/attempt summary. Use matching observation types and comparable windows when describing change.
- For a separate Google Search keyword validation, the caller can authorize a one-keyword, one-market SE Ranking lookup via Treg. On Desktop use `niche_hunter_treg_keyword`. Locally use `brokers.py keyword --keyword KEYWORD --country COUNTRY --treg-budget-usd BUDGET`. Keep search volume, CPC and competition in their own estimate context, distinct from [Semrush](semrush.md), and present this check in the chat addendum.
