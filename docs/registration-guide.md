# Niche Hunter registration guide

Use this checklist for a first installation or to add a provider later. A person with access to the account completes each registration. The agent can check readiness, describe missing permissions and supply the right links. It never needs a password, token, key, browser cookie or one-time code in the conversation.

## Choose a starting point

**Try a report without registering.** Ask for “Trend Hunt using only OpenAI Signals, App Store, Google Trends and Hacker News.” Confirm the mode, storefronts, topic and region. [Signals](https://openai.com/signals/data-download/) supplies monthly aggregates, [Apple](https://rss.marketingtools.apple.com/) supplies storefront data, [Google](https://trends.google.com/trending) supplies a current feed, and [Algolia](https://hn.algolia.com/api) supplies public Hacker News discussions. No OpenAI API subscription, Apple developer membership, Google Cloud project or Algolia key is needed for these routes. The host AI client has its own access requirements.

**For broader coverage**, choose one or more authorized routes per platform. The default selection includes Reddit, TikTok, ChatGPT, YouTube, App Store, Google Trends and Meta Ad Library. Hacker News, X, Instagram, LinkedIn and Pinterest require explicit selection. An existing account can cover several routes. Choosing a particular route may require a separate app review, data license, permission for AI use or budget.

| Goal | Start here | What you will use |
| --- | --- | --- |
| Public feeds, charts and discussions | [Public sources](#public-sources) | No credentials |
| TikTok, Reddit and YouTube content | [Monid](#monid) | Key and applicable source approvals |
| Extra search, ads and creative research | [Treg](#treg) | Key, source permission and wallet authorization |
| TikTok search and recommendations | [TokConnect](#tiktok) | API key or supported browser OAuth |
| YouTube search interest plus videos and replies | [Google Cloud and SerpApi](#youtube) | YouTube Data API key and a Trends source |
| Reddit posts and threads | [Reddit](#reddit) | Approved OAuth access token and User-Agent |
| Ad creatives | [Meta Ad Library](#meta-ad-library) | Eligible app and user access token |
| X posts and threads | [X](#x) | Bearer token and credit approval |
| Instagram media and hashtags | [Instagram](#instagram) | Access token and professional account ID |
| LinkedIn organization posts | [LinkedIn](#linkedin) | Token, organization ID and API version |
| Pinterest trends and pin samples | [Pinterest](#pinterest) | Trends OAuth token, or approved Treg or paid Monid access, or a combination |
| Optional Google keyword check | [Semrush](#semrush) | Connector OAuth, eligible API key or manual web access |

## Install and find the private fields

### Claude Desktop on Apple silicon

1. Open [GitHub Releases](https://github.com/roland19deschain/niche-hunter/releases/latest). Download the macOS ARM64 `.mcpb` extension and `niche-hunter-skill-…zip` from the same release. Leave the ZIP intact. The main plugin ZIP serves other clients.
2. Open **Settings → Desktop app → Extensions → Manage → Advanced settings → Install Extension**. Some clients show Extensions directly under Settings. Choose the MCPB, review its publisher and requested local access, then enable it. If the control is absent on a managed device, ask the administrator about local extensions.
3. Open **Niche Hunter** in Extensions. Enter only the credentials for your chosen routes, in the fields named below. Read each permission switch before enabling it. Save the settings. Leave limits unchanged unless a different budget is intended. Zero turns off the corresponding operation.
4. Open **Customize → Skills**, upload the companion skill ZIP and enable it. If necessary check the file creation capability and your organization's policy for skills.
5. Start a new conversation and ask for a Niche Hunter configuration check only. The agent should use `niche_hunter_status`. If a tool is missing, verify both installed versions, reopen the app and start a fresh chat. No terminal or Python installation is needed for this route.

### Codex and Claude Code

1. Follow [installation and updates](../README.md#install-for-codex) for the plugin. A Codex session in the macOS app with local tools can use the same commands as the CLI. A regular cloud chat cannot read local credentials.
2. Commands below start in the **skill directory** containing `SKILL.md` and `scripts/`. In a checkout, run `cd skills/niche-hunter`. For a marketplace install, ask the agent to locate this directory for your installed version.
3. Run only the matching setup commands yourself in an interactive terminal. Python 3.10+ is needed for direct collection. The Codex TokConnect setup uses Python 3.11+. Input is hidden when entering a secret. Do not include it in the command, an environment dump, a file in the project or a screenshot.
4. Setup writes private settings outside the repository. Owner-only plaintext files still need a protected device and backups. Access in one client does not configure another client's extension.
5. Use the corresponding status command or check the authorized tools. Status checks local configuration only. A successful response from an approved small run is the next check for token validity, permissions, quotas and data coverage.

## Public sources

1. Select the sources by name. With an explicit list the skill skips setup for everything else. The standard window is seven complete calendar days. A monthly release or a current chart may cover a different period.
2. For App Store, confirm a storefront and a topic, chart, app ID or URL. With the Tier 1 preset the two storefronts remain separate. Ratings and review samples have different populations.
3. For Google Trends, confirm the region. Use the public Trending Now feed for a snapshot. To examine related searches for a phrase, open [Explore](https://trends.google.com/trends/explore), set the market and dates, select **Web Search**, and [export related queries](https://support.google.com/trends/answer/4365538). Keep the seed and filters with the CSV. YouTube Search uses a different property.
4. Choose Hacker News explicitly for a search or give a story URL or ID. For ChatGPT, the latest published Signals month is global and may lag your window. No private prompts are accessed.

## Monid

1. Sign in or create an account in the [Monid dashboard](https://app.monid.ai/). Select the intended workspace, open API key management, create a key for this installation and keep it in a password manager. Check account limits and any billing settings before enabling a paid route.
2. Review [Free Social API](https://monid.ai/lp/free-social-api) and the [API documentation](https://docs.monid.ai/). The standard Niche Hunter allowance is 20 shared free data calls per run. It inspects price and input format before collection. Metadata and polling requests are tracked separately.
3. In Desktop, save **Monid API key**. Use **Monid Reddit use permitted** and **Monid YouTube use permitted** only when the intended collection, AI processing, storage and required deletions are permitted. Free TikTok sampling uses the key directly.
4. In a terminal, run `python3 scripts/brokers.py setup monid`, review each prompt separately and run `python3 scripts/brokers.py status`. With an existing key use `python3 scripts/brokers.py setup monid --update-approvals` to review all permissions again.
5. Leave **Paid Pinterest via Monid** disabled for free research. [Pinterest search](https://monid.ai/blog/guides/pinterest-api) is a separate metered operation. See [Pinterest](#pinterest) before turning it on. Exhausting the free allowance does not enable paid search.

## Treg

1. Register at [Treg](https://treg.to/), choose the correct team and create a token in its API settings. Review the [catalog](https://treg.to/catalog), the upstream provider's conditions, [billing and spending controls](https://treg.to/support), wallet balance and team ceiling. Do not assume a starter credit renews.
2. Select the jobs that fit your needs. TikTok can add topic or keyword signals. Google Trends can add Web or YouTube Search interest. X, Instagram and LinkedIn can add public post samples. Meta needs a keyword and one country for this route. SE Ranking is a separate optional keyword lookup. See the [coverage table](../skills/niche-hunter/references/brokers.md#platform-coverage).
3. In Desktop, save **Treg API key**. Enable **Treg source use permitted** only after approving the sources and wallet use. The **Treg budget per run (US cents)** defaults to 50 across all selected Treg sources. Leave **Pinterest via Treg** off unless separately permitted.
4. In a terminal run `python3 scripts/brokers.py setup treg` and `python3 scripts/brokers.py status`. Use `setup treg --update-approvals` with the same script to review existing settings. Direct runs accept `--treg-providers` with comma-separated selected platforms and `--treg-budget-usd` in decimal dollars. Desktop's saved field is in cents.
5. For a first check choose a single platform and review the plan before collection. Compare recorded charges with the team ledger. If a receipt is missing, check the balance before attempting another run. A zero Treg budget disables wallet calls.

## TikTok

1. For the native search route, sign up at [TokConnect](https://app.tokconnect.com/) and review the [connection options](https://tokconnect.com/connect/). Check the available allowance. If an authorized owner has supplied a key privately, skip registration and keep the owner's password out of the workflow.
2. In Desktop enter **TokConnect API key**. Save, enable the extension and check that TikTok is ready. The default allowance is five credits per run.
3. For a local plugin, choose browser sign-in if supported. Open the client's MCP settings, authenticate the TokConnect connection, check the consent screen and return to the client. Verify the tools appear. If the OAuth client is rejected, use the authorized key route if available.
4. For key entry, close the target client. Run `python3 scripts/setup_access.py --client codex` or `python3 scripts/setup_access.py --client claude-code` and restart that client. Choose the configured `niche-hunter-tokconnect` server if a second connector is unauthenticated.
5. Confirm the available search tools and allowance. Monid can supply videos and comments independently. Treg can add discovery keywords. These samples have different meanings. [Detailed access instructions](../skills/niche-hunter/references/access.md)

## YouTube

1. Sign into [Google Cloud Console](https://console.cloud.google.com/). Select your project or create one under the correct account. In [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com), verify the selected project and enable the API.
2. Open [Credentials](https://console.cloud.google.com/apis/credentials), choose **Create credentials → API key** and edit the key. Restrict its API access to **YouTube Data API v3**. Apply any compatible application restrictions and save. Check the project's quotas. Public read operations use this key. [Google authentication guide](https://developers.google.com/youtube/data/guides/authentication)
3. For automatic query discovery, [register with SerpApi](https://serpapi.com/users/sign_up), check the [current plan](https://serpapi.com/pricing) and retrieve the [API key](https://serpapi.com/manage-api-key). Alternatively use approved Treg Trends access or export **YouTube Search** related queries from [Google Trends](https://trends.google.com/trends/explore). Preserve the seed, region, exact dates and property.
4. Desktop uses **YouTube Data API v3 key** and **SerpApi API key**. Omit the latter if you choose a supported CSV or Treg for Trends. Defaults are five SerpApi searches, five YouTube searches and five comment units. These are separate allowances. Monid can supply a separate authorized content sample without the official search-interest series.
5. For direct use, run `python3 scripts/youtube.py setup` for Google and SerpApi, or `python3 scripts/youtube.py setup --csv-only` for Google plus a CSV. Run `python3 scripts/youtube.py status`. For a separate Treg sample, combine it with the native import as described in the [broker guide](../skills/niche-hunter/references/brokers.md).
6. Confirm the permitted retention and analysis under [YouTube policies](https://developers.google.com/youtube/terms/developer-policies). Track refresh and removal deadlines for every copy. Verify a small run separates Top indices, Rising changes, videos and comment likes. [YouTube collection details](../skills/niche-hunter/references/youtube.md)

## Reddit

1. Read the [developer access FAQ](https://support.reddithelp.com/hc/en-us/articles/14945211791892-Developer-Platform-Accessing-Reddit-Data) and [Data API terms](https://redditinc.com/policies/data-api-terms). Sign in and follow the current [access request process](https://support.reddithelp.com/hc/en-us/requests/new?tf_42139884615700=api_request_type_enterprise_clone&ticket_form_id=14868593862164). Commercial research requires an appropriate agreement and written authorization.
2. Describe the real use case, affected communities, estimated request rate, AI processing, local reports, recipients and deletion procedure. Ask what rights, fees and quotas apply. Wait for authorization. Do not select academic research for a commercial project.
3. Register the approved application as directed by Reddit. Follow the [Data API Wiki](https://support.reddithelp.com/hc/en-us/articles/16160319875092-Reddit-Data-API-Wiki) and your approved OAuth flow. Obtain a current token with read permission and a descriptive User-Agent identifying the application, version and operator. The app ID, client secret, password and refresh token do not go into Niche Hunter.
4. Save **Reddit OAuth access token** and **Reddit API User-Agent**. Check **Reddit access approved** only for the authorized purpose. In a terminal use `python3 scripts/reddit.py setup` followed by `python3 scripts/reddit.py status`.
5. Confirm the topic, community or exact thread/comment URL. Keep track of deleted content across saved reports and client copies. The helper does not monitor deletions. If access is pending, consider an independently permitted Monid sample or normalized import, or exclude this provider. [Collection and deletion responsibilities](../skills/niche-hunter/references/reddit.md)

## Meta Ad Library

1. Sign in to Facebook, visit [Ad Library API setup](https://www.facebook.com/ads/library/api/) and complete the identity and location checks requested for your account. Access to the public search page alone does not establish API access.
2. Register with [Meta for Developers](https://developers.facebook.com/) and open [My Apps](https://developers.facebook.com/apps/). Choose or create the app for this use. Complete the app details and permissions required by the Ad Library onboarding flow.
3. Use the approved token flow for that app. If directed to [Graph API Explorer](https://developers.facebook.com/tools/explorer/), select your app and authorized user, obtain the access token and check its expiration. Confirm access to the [Ads Archive](https://developers.facebook.com/docs/graph-api/reference/ads_archive/).
4. Store **Meta Ad Library access token** or use `python3 scripts/meta_ads.py setup` and `python3 scripts/meta_ads.py status`. Replace expiring tokens through the authorized app.
5. Confirm the Meta region separately. The native route covers supported EU countries. The alternative Treg route needs one country and a keyword. Report ad creative and dates as observed. The listing cannot establish conversion performance. [Meta scope](../skills/niche-hunter/references/meta.md)

## X

1. Sign in to the [X Developer Console](https://console.x.com/). Follow the [developer portal guide](https://docs.x.com/fundamentals/developer-portal), describe the intended use and select or create the project and app.
2. Verify access to the required read endpoints. Check [pricing](https://docs.x.com/x-api/getting-started/pricing), available credits and spending controls. Agree on a budget with the account owner. A one-request limit does not fix a per-resource bill.
3. Open the app's key and token settings. Generate or retrieve the app bearer token for permitted read operations. Do not enter the consumer secret or an OAuth client ID instead.
4. Use **X access token** and **X API use approved** or run `python3 scripts/social.py x setup` and `python3 scripts/social.py x status`. Confirm authorization for API credits, analysis and retention.
5. Choose a query, post, thread or account timeline. [Recent Search](https://docs.x.com/x-api/posts/search-recent-posts) has a seven-day horizon. If a longer period was requested, report actual coverage. A Treg topic search or current trend snapshot is a separate option.

## Instagram

1. Check that the account is professional and connected to a Facebook Page that you can manage. This adapter uses the [Instagram API with Facebook Login](https://www.postman.com/meta/instagram/documentation/6yqw8pt/instagram-api).
2. In [Meta My Apps](https://developers.facebook.com/apps/), select or create the approved app, configure the Instagram use case with Facebook Login and register the exact redirect URI of your authorized application. Request the required Page and Instagram read permissions for that setup. Complete App Review and public-content access for hashtag discovery where applicable.
3. Have the authorized Page operator sign in and consent. Use the app's Page lookup to resolve the linked `instagram_business_account.id`. Record that numeric Instagram ID separately from the Page ID, username and app ID. Obtain the eligible access token.
4. Enter **Instagram access token**, **Instagram professional account ID** and **Instagram API use approved**, or use `python3 scripts/social.py instagram setup` and `python3 scripts/social.py instagram status`.
5. Choose one supported scope. Use account media, a media ID or an approved hashtag. Recent hashtag results represent a rolling snapshot. Treg's keyword Reels route is separate. [Social scope reference](../skills/niche-hunter/references/social.md)

## LinkedIn

1. Open [LinkedIn Developers](https://www.linkedin.com/developers/apps/), select or create an app, associate the intended organization Page and arrange Page administrator verification where requested.
2. Request Community Management API access for the intended organization use. Review the [Posts API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/posts-api) and [Comments API](https://learn.microsoft.com/en-us/linkedin/marketing/community-management/shares/comments-api). Confirm organization read permissions such as `r_organization_social` and the required member/Page role.
3. Configure an exact redirect URL in the app's authentication settings. Use its approved OAuth flow with an authorized member. Obtain the current access token, the numeric organization ID and a currently supported Marketing API release in `YYYYMM` form. A Page slug is insufficient.
4. Save **LinkedIn access token**, **LinkedIn organization ID**, **LinkedIn API version** and **LinkedIn API use approved**. Alternatively use `python3 scripts/social.py linkedin setup` followed by `python3 scripts/social.py linkedin status`.
5. Select the authorized organization or a known accessible post URN. Verify the app can read replies. Treg can separately sample public keyword results. Keep organization coverage distinct from public search.

## Pinterest

### Confirm permitted use first

Review [Pinterest developer guidelines](https://policy.pinterest.com/en/developer-guidelines). For platform insights, benchmarking or competitive research, obtain explicit written authorization from Pinterest. Its guidelines accept email for this authorization and restrict storage separately. Explain the markets, purposes, fields, analysis in the chosen AI client, any forwarding of terms to search suppliers, local report formats, recipients and deletion schedule. Confirm permission for each operation, including retention beyond any standard exceptions. Keep approval records with the account owner. If uncertain, leave the affected switches off. A search subscription does not settle data rights.

### Official regional search trends

1. [Create or convert a Pinterest business account](https://help.pinterest.com/en/business/article/get-a-business-account). Use the business account that will administer the app. Open [Pinterest My Apps](https://developers.pinterest.com/apps/) and follow [Connect an app](https://developers.pinterest.com/docs/getting-started/connect-app/).
2. Create or choose the app. Provide accurate ownership, purpose, website and privacy information. Register the exact redirect URI used by the app. Request the access level needed for [Trends](https://developers.pinterest.com/docs/analytics-and-reports/trends/) and the intended use. The operator should confirm endpoint and market eligibility before distributing access.
3. Follow [OAuth authorization](https://developers.pinterest.com/docs/getting-started/set-up-authentication-and-authorization/). The app requests `user_accounts:read` with a fresh state value and its registered redirect. The authorizing user signs in and approves access. The app validates state at its callback and exchanges the one-time authorization code for the token on the trusted side. The [v5 API definition](https://github.com/pinterest/api-description/blob/main/v5/openapi.yaml) documents the trending keywords endpoint.
4. Enter only the resulting **Pinterest OAuth access token**. Enable **Pinterest Trends use permitted** for the approved use. For the CLI, run `python3 scripts/brokers.py setup pinterest` followed by `python3 scripts/brokers.py status`. The skill does not register a callback, exchange codes, store the app secret or refresh tokens automatically. When the token expires, use the app to renew it and repeat setup with `--replace`.
5. Explicitly select Pinterest and choose a supported market. The fallback is US. Some markets use a group such as `GB+IE`. Use the exact supported code. Confirm the scope before running. A topic filters the current lists with a single phrase. Without one, the route samples the region's top lists.

### Search pins with one or both brokers

1. Configure [Treg](#treg) or [Monid](#monid) first. Check [Treg's Pinterest catalog](https://treg.to/catalog/pinterest) or [Monid's operation guide](https://monid.ai/blog/guides/pinterest-api) for current availability and cost. An official Trends token is unnecessary for these permitted pin searches.
2. With Treg, enable both **Treg source use permitted** and **Pinterest via Treg**. With Monid, enable **Paid Pinterest via Monid** only with a separate spending decision. CLI users with saved keys can run `python3 scripts/brokers.py setup treg --update-approvals` and `python3 scripts/brokers.py setup monid --update-approvals`. Review all answers for the selected service, including existing non-Pinterest settings.
3. Check limits below. Leave switches off and both wallet budgets at zero for a no-wallet run. With a topic, the brokers search that phrase. Without one, they can receive terms from the official lists or catalog seeds. Both can reach ScrapeCreators. Matching pins count once, with separate delivery records.
4. Compare the saved observations with the actual plan. The Trends region applies to official lists only. A pin search gives a content sample without verified geography or absolute search demand. Undated pins are snapshot context. Current supplier changes can refer to dates outside the requested window.

| Desktop field | Default | Direct preflight and collection |
| --- | --- | --- |
| Pinterest Trends calls per run | 3 lists, growing, monthly and seasonal. Four includes yearly. | `--pinterest-calls 3` |
| Pinterest searches per service per run | Up to 3 pages each for authorized Monid and Treg | `--pinterest-search-calls 3` |
| Monid Pinterest planning budget (US cents) | 1 cent, separate from free calls | `--monid-pinterest-cents 1` |
| Treg budget per run (US cents) | 50 cents shared across all selected Treg sources | `--treg-budget-usd 0.50` |

Niche Hunter plans at most USD 0.002 per pin page. Treg receives a request ceiling. Monid pricing is inspected before the run and its cap is an estimate, without a guaranteed server-side ceiling. A missing or unexpected receipt stops additional pages for that route. Reconcile actual spending with each dashboard. A zero search limit turns off both pin routes while retaining authorized Trends. Zero Trends calls leaves only authorized pin routes.

## Semrush

1. Create or sign into a [Semrush account](https://www.semrush.com/). Decide whether a manual [Keyword Overview](https://www.semrush.com/analytics/keywordoverview/) check is sufficient. Free website allowances do not supply automatic API calls.
2. For the [official connector](https://developer.semrush.com/api/v4/introduction/semrush-mcp/), confirm subscription eligibility. In Desktop, open **Customize → Connectors → Semrush** and sign in. Other clients can follow [the client setup instructions](../skills/niche-hunter/references/semrush.md#access-by-client).
3. For [direct API access](https://developer.semrush.com/api/v4/get-started/api-access/), verify v4 SEO API permissions, units and AI integration rights. Enter **Semrush API key** and **Semrush extension access approved**, or run `python3 scripts/semrush.py setup` and `python3 scripts/semrush.py status`.
4. Confirm one keyword and one country database. Treat the results as estimates in a conversation-only check. They stay out of saved reports.

## Agent checklist and troubleshooting

1. On first setup, give a short overview of public routes, native accounts and optional brokers. Link this guide. A setup-only request ends at a readiness summary. For a research run, confirm Product Hunt or Trend Hunt first, apply the selected list and exclusions, and request only missing access.
2. Use the same topic, dates, region, providers, targets and budgets for status and collection. Reuse existing connections. A selected provider with no supported route requires setup or explicit exclusion. Never silently spend credits, assume the caller has rights, or ask for a secret in chat.
3. If a provider is unconfigured, check the selected client, extension version, saved fields, permission switches, caps and supported region. If authentication fails, renew the token with the issuing app. For forbidden access, check permissions, approval tier and target ownership. For rate limits, wait for the applicable reset or reduce the next run.
4. For missing or unexpected charges, stop the affected calls and compare the service ledger with the run receipts. Preserve unknown charges as unknown. Do not retry to test a paid operation.
5. A successful first run should show the actual sample and time scope for each provider, with distinct observations after merging. Review the local Markdown and PDF, check retention obligations, and remove exports when required. For suspected credential disclosure, revoke the token at the provider before replacing saved settings. Local removal alone does not revoke a key.
