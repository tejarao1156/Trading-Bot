# OpenRouter free models and zero-cost, rate-limit-aware LLM model rotation (with fallback free tiers) — researched 2026-09-02/03

Research conducted 2026-09-02/03 by an automated agent with web access, then
adversarially fact-checked where the API permitted. 31 findings, 14 recommendations, 17 edge cases.

Every fact carries its source URL and a confidence rating. Facts marked low
confidence were not used as load-bearing inputs to the PRD.

---

## Findings

### 1. [high] OpenRouter free model variants (model IDs ending in ':free') are limited to 20 requests per minute. Daily cap: 50 requests/day if the account has purchased fewer than 10 credits (USD) in total; 1,000 requests/day once at least 10 credits have ever been purchased.

- Source: https://openrouter.ai/docs/api-reference/limits
- Dated: accessed 2026-09-02 (page has no visible last-updated date)
- Notes: Corroborated by https://openrouter.ai/docs/faq ('50 free model API requests per day' / '1000 requests per day' with >= $10 purchased). The purchase is a lifetime cumulative threshold, not a balance requirement.

### 2. [high] The free-model daily/minute caps are account-wide across ALL :free models, not per model: 'Making additional accounts or API keys will not affect your rate limits, as we govern capacity globally.'

- Source: https://openrouter.ai/docs/api-reference/limits
- Dated: accessed 2026-09-02
- Notes: The docs never say 'per model'; the limit is described for 'free model variants' collectively and capacity is governed globally. Treat 50 (or 1,000) as the total daily budget across every :free model and every key on the account. Third-party sources (e.g. https://ask-coreai.com/blog/openrouter-free-models-2026-limits-catches) also state the 50/day is a total across free models.

### 3. [high] Buying >= $10 of credits once (credits never expire) raises the free-model daily cap from 50 to 1,000. Stripe purchases carry a 5.5% fee ($0.80 minimum); crypto (Coinbase) 5%. There is no markup on inference itself.

- Source: https://openrouter.ai/docs/faq
- Dated: accessed 2026-09-02
- Notes: So a one-time ~$10.80 spend is the cheapest way to get 20x the free-model budget while still paying $0 per call on :free models. GET /api/v1/key returns is_free_tier=false once credits have been purchased.

### 4. [high] If the account balance goes negative you get 402 Payment Required 'including for free models'; adding credits to restore a positive balance re-enables access.

- Source: https://openrouter.ai/docs/api-reference/limits
- Dated: accessed 2026-09-02
- Notes: A $0-balance account that never bought credits is not negative, so pure-free accounts are unaffected unless a paid call slipped through.

### 5. [high] On 429, OpenRouter responses include X-RateLimit-Limit, X-RateLimit-Remaining and X-RateLimit-Reset headers; docs say 'Retry with exponential backoff and honor the Retry-After header when present.'

- Source: https://openrouter.ai/docs/api_reference/limits.md
- Dated: accessed 2026-09-02
- Notes: The documented 429 body text for the daily cap (third-party reports, e.g. https://blog.csdn.net/weixin_43968541/article/details/147693475 and n8n community) is 'Rate limit exceeded: free-models-per-day. Add 10 credits to unlock 1000 free model requests per day'; per-minute variant is 'free-models-per-min'. Parse error.message for 'free-models-per-day' vs 'free-models-per-min' to decide between a 24h stop and a short backoff.

### 6. [high] GET https://openrouter.ai/api/v1/key (Authorization: Bearer <key>) returns label, limit, limit_remaining, limit_reset, usage, usage_daily, usage_weekly, usage_monthly, byok_usage*, is_free_tier, is_management_key, is_provisioning_key (deprecated), include_byok_in_limit, expires_at, and rate_limit (marked 'Deprecated - legacy rate limit info').

- Source: https://openrouter.ai/docs/api/api-reference/api-keys/get-current-api-key.md
- Dated: accessed 2026-09-02
- Notes: usage_* fields are in USD, so they do NOT report free-request counts; the bot must keep its own free-request counter. rate_limit object is deprecated — do not rely on it for the free-model quota.

### 7. [high] As of 2026-09-02 the public GET https://openrouter.ai/api/v1/models endpoint lists 424 models, of which 21 have $0 prompt+completion pricing: 18 ':free'-suffixed models, the 'openrouter/free' router, and 2 $0 audio-output previews (google/lyria-3-clip-preview, google/lyria-3-pro-preview — not usable for text tasks).

- Source: https://openrouter.ai/api/v1/models
- Dated: fetched 2026-09-02
- Notes: The list churns weekly; free variants appear/disappear without notice. The bot should refresh this list at startup and periodically rather than hard-coding IDs.

### 8. [high] Free text models available 2026-09-02 (id | context | max output | tools | response_format | structured_outputs | provider): z-ai/glm-5.2:free | 256K | 230,400 | yes | yes | yes | Decart (fp4); nvidia/nemotron-3-super-120b-a12b:free | 262K | 235,929 | yes | yes | yes | Nvidia; liquid/lfm-2.5-2.6b:free | 65K | 8,192 | yes | yes | yes | Liquid (fp8); dots-studio/dots-3-note-preview:free | 512K | 460

,800 | yes | yes | yes | AtlasCloud (fp8); minimax/minimax-m3:free | 1M | 943,718 | yes | yes | no | GMICloud (fp8); minimax/minimax-m2.7:free | 196K | 176,947 | yes | yes | no | GMICloud (fp8); google/gemma-4-31b-it:free | 262K | 32,768 | yes | yes | no | Google AI Studio; google/gemma-4-26b-a4b-it:free | 262K | 32,768 | yes | yes | no | Google AI Studio.

- Source: https://openrouter.ai/api/v1/models
- Dated: fetched 2026-09-02 (per-endpoint provider data from /api/v1/models/{id}/endpoints)
- Notes: These 8 support response_format (JSON mode) — the best candidates for a bot that needs strict JSON. Only glm-5.2, nemotron-3-super, lfm-2.5 and dots-3-note advertise 'structured_outputs' (json_schema). Every free model has exactly ONE provider endpoint, so provider-level fallback within a free model does not exist — fallback must be across models.

### 9. [high] Free text models WITHOUT response_format support (tools only): nvidia/nemotron-3.5-lightning:free (1M ctx, 65,536 out, Nvidia, nvfp4); nvidia/nemotron-3-ultra-550b-a55b:free (1M, 65,536, Nvidia); nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free (256K, 65,536, Nvidia, status -2 / 90% uptime at fetch time); cohere/north-mini-code:free (256K, 64,000, Cohere); inclusionai/ling-3.0-flash-fin:free (26

2K, 32,768, Novita — finance-tuned); poolside/laguna-s-2.1:free and laguna-xs-2.1:free (262K, 32,768, Poolside); thinkingmachines/inkling:free and inkling-small:free (1M ctx, 262,144 out, tools but no tool_choice, Thinking Machines). nvidia/nemotron-3.5-content-safety:free has neither tools nor response_format (classifier only).

- Source: https://openrouter.ai/api/v1/models
- Dated: fetched 2026-09-02
- Notes: All free models expose 'reasoning' in supported_parameters — reasoning tokens inflate latency and output; set reasoning effort low / disable where possible for a 1-2 minute cadence.

### 10. [high] 'openrouter/free' is a $0 router that 'selects free models at random from the models available on OpenRouter' and 'smartly filters for models that support features needed for your request such as image understanding, tool calling, structured outputs'. Listed context 200K; released 2026-02-01; the model page says it routes among 24 free-variant models.

- Source: https://openrouter.ai/openrouter/free
- Dated: accessed 2026-09-02
- Notes: Random selection means non-deterministic quality/latency; the returned 'model' field tells you what was used. Still counts against the same 50/1,000 daily free budget.

### 11. [high] The 'models' request parameter is an array of fallback model IDs; 'any error can trigger the use of a fallback model, including: Context length validation errors, Moderation flags for filtered models, Rate-limiting, Downtime'. 'Requests are priced using the model that was ultimately used' and the response 'model' field reveals which one ran. No documented maximum array length.

- Source: https://openrouter.ai/docs/guides/routing/model-fallbacks
- Dated: accessed 2026-09-02
- Notes: Caveat for a free-only bot: put ONLY :free IDs in 'models' or a fallback could silently bill a paid model. Also, the account-wide free daily cap 429 will hit every :free entry in the array, so server-side fallback does not rescue you from 'free-models-per-day'.

### 12. [medium] The 'route' request field is deprecated: 'Use providers.sort.partition instead. Backwards-compatible alias for providers.sort.partition.' The 'user' field is a 'Per-end-user identifier for abuse isolation'. Header 'X-OpenRouter-Metadata: enabled' opts in to 'surface routing metadata on the response under openrouter_metadata'.

- Source: https://openrouter.ai/docs/api/api-reference/chat/create-a-chat-completion.md
- Dated: accessed 2026-09-02
- Notes: The OpenAPI ChatResult schema shows no top-level 'provider' field (id, model, object, created, choices, system_fingerprint, usage, openrouter_metadata). Many clients observe a top-level 'provider' string in practice; verify empirically and prefer openrouter_metadata.

### 13. [high] Provider routing object fields and defaults: order (string[]), allow_fallbacks (default true), require_parameters (default false), data_collection ('allow' | 'deny', default 'allow'), only, ignore, quantizations, sort (price|throughput|latency), max_price, zdr (boolean), enforce_distillable_text. Default routing is price-based load balancing weighted by inverse square of price among providers with

out significant outages in the last 30s; specifying sort or order disables load balancing.

- Source: https://openrouter.ai/docs/features/provider-routing
- Dated: accessed 2026-09-02
- Notes: For free models there is one provider each, so provider routing is mostly irrelevant — except 'max_price': {prompt:0, completion:0} which is a useful hard guard against ever being routed to a paid endpoint. 'require_parameters: true' plus response_format guarantees you only hit endpoints that honour JSON mode (else 'the request will fail with an error indicating lack of support').

### 14. [high] OpenRouter error JSON shape: {error:{code:number, message:string, metadata?:object}}. Codes: 400 bad request; 401 invalid credentials; 402 insufficient credits; 403 'insufficient permissions, guardrail block, or moderation flag'; 408 timeout; 429 'You are being rate limited'; 502 'Your chosen model is down or we received an invalid response from it'; 503 'no available model provider meets your rou

ting requirements'. Typed error_type values include rate_limit_exceeded (429), provider_overloaded (503), provider_unavailable (502), payment_required (402), context_length_exceeded (400), not_found (404), timeout (504).

- Source: https://openrouter.ai/docs/api-reference/errors
- Dated: accessed 2026-09-02
- Notes: Provider-originated 5xx have their message replaced with a generic string and provider_code omitted, but error_type is still present. Moderation metadata: reasons[], flagged_input (<=100 chars), provider_name, model_slug.

### 15. [high] Mid-stream errors during SSE streaming arrive with HTTP 200 and an SSE event whose choices[].finish_reason == 'error'; only pre-stream errors get real HTTP status codes. The SSE stream 'will occasionally contain a comment payload, which you should ignore' (e.g. ': OPENROUTER PROCESSING').

- Source: https://openrouter.ai/docs/api_reference/errors-and-debugging.md
- Dated: accessed 2026-09-02
- Notes: For a short-answer bot, use non-streaming calls so every failure is a clean HTTP status.

### 16. [high] OpenAI-compatible endpoint: base URL https://openrouter.ai/api/v1, POST /chat/completions, header 'Authorization: Bearer <OPENROUTER_API_KEY>'. Optional headers: 'HTTP-Referer' (identifies your app on openrouter.ai) and 'X-OpenRouter-Title' (alias 'X-Title'). 'If the chosen model doesn't support a request parameter... the parameter is ignored.' The response 'usage' object includes prompt_tokens, c

ompletion_tokens, total_tokens, optional cost/cost_details, cached/reasoning token breakdowns, and is_byok.

- Source: https://openrouter.ai/docs/api-reference/overview
- Dated: accessed 2026-09-02
- Notes: Works with the stock openai Python/JS SDKs by setting base_url. Because unsupported params are silently ignored, do not assume JSON mode was applied unless require_parameters:true was set — always validate the JSON.

### 17. [high] OpenRouter's own retention: 'OpenRouter does not store prompts or responses by default — only metadata (tokens, latency)'. 'Private Input & Output Logging' is off by default; 'OpenRouter Use of Inputs/Outputs' (lets OpenRouter use data to improve product, 1% discount) is off by default; 'Any prompt retention on OpenRouter is always opt-in'. Privacy policy (Last Updated Aug 31, 2026): 'OpenRouter d

oes not use your Inputs or Outputs for model training' but 'Some Model Providers may use your Inputs and Outputs for model training or improvement.'

- Source: https://openrouter.ai/docs/guides/privacy/data-collection.md
- Dated: accessed 2026-09-02; privacy policy dated 2026-08-31
- Notes: Second source: https://openrouter.ai/privacy

### 18. [high] Provider-level training is controlled in account settings: 'you can set whether you would like to allow routing to providers that may train on your data', with 'separate settings for paid and free models'. Each provider endpoint carries a binary 'training' flag and a retention policy; 'OpenRouter does not have routing rules that change based on data retention policies' (only on training/logging).

- Source: https://openrouter.ai/docs/features/privacy-and-logging
- Dated: accessed 2026-09-02
- Notes: Third-party reports (e.g. https://ask-coreai.com/blog/openrouter-free-models-2026-limits-catches, answeroverflow thread) name the toggles 'Free endpoints that may train on request data' and 'Free endpoints that may publish prompts' and state that if either is off you get 404 'No endpoints available matching your guardrail restrictions and data policy' for most free models. The official help-center article (openrouter.zendesk.com/hc/en-us/articles/51690904755227) exists but returned HTTP 403 to fetch — treat exact toggle names as medium confidence.

### 19. [medium] Practical privacy implication: most free endpoints are served by providers that may train on and/or publish prompts (the price of $0), so a bot using :free models should assume prompts (news headlines, your analysis instructions, any position data you include) can be retained, trained on, or published. 'data_collection: deny' or ZDR will filter out most/all free endpoints.

- Source: https://openrouter.ai/docs/features/provider-routing
- Dated: accessed 2026-09-02
- Notes: Inference from the documented behaviour of data_collection='deny' ('providers which do not collect user data') plus the free-model privacy toggles. ZDR endpoints list: https://openrouter.ai/api/v1/endpoints/zdr (https://openrouter.ai/docs/guides/features/zdr.md). Not verified which, if any, free endpoints are ZDR.

### 20. [high] Google Gemini API: the official rate-limits page (updated 2026-09-02) no longer publishes a per-model free-tier table; it says 'Rate limits depend on a variety of factors (such as your usage tier) and can be viewed in Google AI Studio' (https://aistudio.google.com/rate-limit). 'Rate limits are applied per project, not per API key.' Free tier requires only an active project; Tier 1 requires linking

 an active billing account.

- Source: https://ai.google.dev/gemini-api/docs/rate-limits
- Dated: page last updated 2026-09-02
- Notes: Third-party snapshots disagree: aipromptshub (June 2026) reports Gemini 2.5 Flash free = 10 RPM / ~250K TPM / 100 RPD and 2.5 Pro = 5 RPM / 100 RPD; other blogs claim 250 RPD (2.5 Flash) or 1,500 RPD (Gemini 3 Flash). Low confidence on any number — read your own AI Studio rate-limit page.

### 21. [high] Gemini API free tier: 'Content used to improve our products: Yes' (paid tier: not used). Models with a free tier include Gemini 3.8/3.7/3.6/3.5 Flash, 3.5 and 3.1 Flash-Lite, 2.5 Pro/Flash/Flash-Lite, Gemma 4, plus preview/live/TTS variants.

- Source: https://ai.google.dev/gemini-api/docs/pricing
- Dated: page last updated 2026-09-02
- Notes: Same training caveat as OpenRouter free endpoints. Gemini exposes an OpenAI-compatible endpoint (https://generativelanguage.googleapis.com/v1beta/openai/) — not re-verified in this session.

### 22. [high] Groq Free plan limits (per organization, not per user/key) for current text models: openai/gpt-oss-120b, openai/gpt-oss-20b, openai/gpt-oss-safeguard-20b, qwen/qwen3.6-27b, qwen/qwen3.8-27b — each 30 RPM, 1,000 RPD, 8K TPM, 200K TPD. groq/compound and compound-mini: 30 RPM, 250 RPD, 70K TPM. Exceeding returns HTTP 429 with retry-after (seconds) plus x-ratelimit-limit/remaining/reset-requests and -

tokens headers.

- Source: https://console.groq.com/docs/rate-limits
- Dated: accessed 2026-09-02 (no page date)
- Notes: llama-3.3-70b-versatile and llama-3.1-8b-instant still appear on https://console.groq.com/docs/models as production models but their rows were NOT in the fetched Free-plan table — their free limits are unconfirmed. The 200K tokens/day cap, not 1,000 RPD, is usually the binding constraint (~130 calls/day at 1,500 tokens/call). A paid 'Developer' plan raises limits; whether the Free plan needs a card was not verifiable.

### 23. [high] Cerebras no longer offers an open free tier: the tier is now 'Free Trial' — 'New accounts receive $5 in free credits after adding a verified payment method. These credits expire 30 days after they're granted.' Trial limits: gpt-oss-120b and gemma-4-31b each 5 RPM, 30K TPM, 1M TPH, 1M TPD. Developer (pay-as-you-go, from $10) gets e.g. 1K RPM / 1M TPM on gpt-oss-120b.

- Source: https://inference-docs.cerebras.ai/support/rate-limits
- Dated: accessed 2026-09-02
- Notes: Pricing page https://www.cerebras.ai/pricing confirms '$5 in free credits' and Developer 'starting at $10'. Not zero-cost in spirit (card required, credits expire) — exclude from a strictly $0 design or treat as a 30-day burst resource.

### 24. [high] Mistral La Plateforme: 'Free mode (the default) has the lowest limits, intended for evaluation and prototyping'; exact limits are only shown in the Admin Console at https://admin.mistral.ai/plateforme/limits. Higher tiers are unlocked by cumulative billing (Tier 1: enable pay-as-you-go; Tier 2 >$20; Tier 3 >$100; Tier 4 >$500). 'Adding credits does not raise your rate limits.'

- Source: https://help.mistral.ai/en/articles/698531-why-am-i-hitting-api-rate-limits-and-how-do-i-increase-them
- Dated: article 'updated over 3 weeks ago' as of 2026-09-02
- Notes: Third-party sources (pricepertoken.com, free-model.com, meetily.ai) report the free Experiment tier at 1 request/second, 500K tokens/minute, ~1B tokens/month, requiring phone verification, no card, and that free-tier inputs/outputs may be used for training unless you opt out in the Admin Console privacy menu. Both official help articles on the Experiment plan (455206, 450104) returned 404 — those numbers are MEDIUM confidence and must be read from your own console.

### 25. [high] GitHub Models is gone: 'As of July 30, 2026, GitHub Models has been fully retired. The playground, model catalog, inference API, and bring your own key (BYOK) are no longer available to any customer.' New customers were cut off 2026-06-16; brownouts 2026-07-16 and 07-23. Recommended replacements: Microsoft/Azure AI Foundry and GitHub Copilot.

- Source: https://github.blog/changelog/2026-07-30-github-models-is-now-retired/
- Dated: 2026-07-30
- Notes: Also https://docs.github.com/en/github-models. Remove GitHub Models from any fallback list.

### 26. [high] Cloudflare Workers AI: '10,000 Neurons per day at no charge', then $0.011 per 1,000 Neurons. Neuron cost per million tokens (input/output): Llama 3.3 70B 26,668 / 204,805; Llama 3.1 8B 25,608 / 75,147; GPT-OSS 120B 31,818 / 68,182; GPT-OSS 20B 18,182 / 27,273; Qwen3-30B 4,625 / 30,475.

- Source: https://developers.cloudflare.com/workers-ai/platform/pricing/
- Dated: page last updated 2026-08-28
- Notes: Worked example at 1,200 input + 300 output tokens per call: gpt-oss-20b ~30 neurons -> ~330 calls/day free; qwen3-30b ~15 neurons -> ~680 calls/day; gpt-oss-120b ~59 neurons -> ~170/day; llama-3.3-70b ~93 neurons -> ~107/day. Exceeding the free allotment bills the account only if a Workers Paid plan is attached; on the free plan the daily allotment is a hard stop.

### 27. [high] Cloudflare Workers AI rate limits: default '300 requests per minute' for text generation; 'frontier models' (Kimi K2.6, Kimi K2.7-Code, GLM-5.2) are limited 'per account, per model' to 20 rpm on standard billing or 50 rpm with prepaid AI Gateway credits. Text models with function calling include @cf/openai/gpt-oss-120b, @cf/openai/gpt-oss-20b, @cf/meta/llama-3.3-70b-instruct-fp8-fast, @cf/qwen/qwe

n3-30b-a3b-fp8, @cf/google/gemma-4-26b-a4b-it, @cf/zhipu/glm-5.2, @cf/moonshot/kimi-k2.6.

- Source: https://developers.cloudflare.com/workers-ai/platform/limits/
- Dated: limits page updated 2026-08-07; models page 2026-08-12
- Notes: Models catalogue: https://developers.cloudflare.com/workers-ai/models/. Workers AI exposes an OpenAI-compatible endpoint (/ai/v1/chat/completions) — not re-verified in this session.

### 28. [high] Hugging Face Inference Providers: free users get '$0.10, subject to change' of monthly credits (PRO: $2.00/month; Team/Enterprise $2.00 per seat), spent on 200+ provider-hosted models at provider cost with 'no markup from Hugging Face'. After credits are exhausted, continued use requires buying credits. OpenAI-compatible base URL: https://router.huggingface.co/v1 with Bearer HF_TOKEN.

- Source: https://huggingface.co/docs/inference-providers/en/pricing
- Dated: accessed 2026-09-02
- Notes: $0.10/month is roughly 1M tokens of a $0.10/M model, i.e. a few hundred short calls per MONTH — only useful as an emergency last-resort hop.

### 29. [high] OpenRouter's :free variant docs say only that free variants 'provide access to models without cost, but may have different rate limits or availability compared to paid versions'; the FAQ adds free models have 'low rate limits' and are 'usually not suitable for production use'.

- Source: https://openrouter.ai/docs/guides/routing/model-variants/free.md
- Dated: accessed 2026-09-02
- Notes: Second source: https://openrouter.ai/docs/faq. Design the bot to degrade gracefully (rule-based/no-LLM mode) when the free budget is exhausted.

### 30. [high] Public per-model endpoint metadata is available without an API key at GET https://openrouter.ai/api/v1/models/{author}/{slug}:free/endpoints, returning provider_name, context_length, max_completion_tokens, quantization, supported_parameters, status and uptime_last_30m for each endpoint.

- Source: https://openrouter.ai/api/v1/models/z-ai/glm-5.2:free/endpoints
- Dated: fetched 2026-09-02
- Notes: Observed uptime_last_30m ranged 90% (nemotron-3-nano-omni, status -2) to 100%; use status<0 or uptime<95% to demote a model in the rotation before wasting a daily-quota request on it.

### 31. [low] OpenRouter usage tiers for free requests reset on a rolling window rather than at a fixed UTC midnight, and requests rejected with 429 still count toward the daily quota — per third-party analyses; OpenRouter's own docs do not state the reset semantics.

- Source: https://ask-coreai.com/blog/openrouter-rate-limits-explained-how-to-avoid
- Dated: accessed 2026-09-02
- Notes: Unverified against primary source. The safe design is to track X-RateLimit-Reset from the first 429 and treat the window as opaque.

---

## Recommendations

- Spend the one-time ~$10.80 (10 credits + 5.5% Stripe fee) on OpenRouter before launch. It converts the free budget from 50 to 1,000 requests/day while every :free call still costs $0, and it is the single highest-leverage decision in the whole design. Without it, a 6.5-hour trading session gets one free call every ~8 minutes.
- Budget math for the bot: US regular hours = 390 minutes. 1-minute cadence = 390 calls; 2-minute cadence = 195 calls. With 1,000/day the 1-minute cadence fits with ~600 spare for retries and a second 'validate' call; extending to 4am-8pm ET (960 minutes) at 1-minute cadence hits the 1,000 cap with no headroom, so use 2-minute cadence outside RTH or gate calls on 'new headline seen' rather than a fixed timer. Without credits (50/day) run event-driven only and cap at ~45 LLM calls/day.
- Build the rotator as a token-bucket ledger per (provider, model) with three counters: per-minute (OpenRouter 20 RPM account-wide; Groq 30 RPM/model; Cerebras 5 RPM), per-day requests (OpenRouter 50/1,000 account-wide; Groq 1,000/model), and per-day TOKENS (Groq 200K TPD/model; Cloudflare 10,000 neurons/day; Cerebras 1M TPD). Track OpenRouter's budget at the ACCOUNT level, not per model — rotating among :free models does not multiply the quota.
- Order the tiers by cost of a wasted request: (1) OpenRouter :free models that support response_format (glm-5.2, nemotron-3-super-120b, gemma-4-31b/26b, minimax-m3/m2.7, lfm-2.5, dots-3-note) with 'require_parameters': true, 'max_price': {prompt:0, completion:0}; (2) Groq gpt-oss-120b / gpt-oss-20b / qwen3.6-27b (four separate 200K-TPD buckets ≈ 500+ short calls/day combined); (3) Cloudflare Workers AI qwen3-30b-a3b or gpt-oss-20b (~330-680 calls/day free); (4) Mistral Experiment tier if the console confirms ~1 RPS / 1B tokens-month (potentially the largest free pool — verify in Admin Console and accept training terms); (5) Gemini free tier only after reading your project's AI Studio rate-limit page; (6) Hugging Face $0.10/month as last resort. Drop GitHub Models (retired 2026-07-30) and treat Cerebras as a 30-day trial, not a free tier.
- Classify OpenRouter failures by error.message / error_type, not just status: 429 containing 'free-models-per-day' -> mark the WHOLE OpenRouter provider exhausted until X-RateLimit-Reset (do not try other :free models); 429 'free-models-per-min' -> sleep to the next minute; 402 -> stop all OpenRouter calls and alert (balance went negative); 503/502/404 'No endpoints' -> demote that model for 15-30 minutes and try the next; 400 context_length_exceeded -> shrink the prompt, do not retry the same payload.
- Use OpenRouter's server-side 'models' fallback array ONLY with :free IDs (any error triggers fallback and the request 'is priced using the model that was ultimately used', so a paid ID in the list can silently cost money). Because the daily cap is account-wide, server-side fallback only helps with model-specific outages/moderation, so pair it with the client-side ledger for the daily budget.
- Keep prompts small: the news evaluation should be ~600-1,200 input tokens with a fixed system prompt and a JSON schema for output (e.g. {sentiment, magnitude, tickers, confidence, action}). This keeps Groq's 200K TPD and Cloudflare's neuron budget stretched to 300+ calls/day, and keeps free reasoning models from burning minutes of latency. Set max_tokens ~200-300 and reasoning effort low/off where the model exposes it.
- Always validate model output against the JSON schema locally. OpenRouter silently ignores unsupported params unless require_parameters:true, and even with structured outputs 'exact compliance is not guaranteed on every endpoint'. On invalid JSON, retry once on a different model (count both against the budget), then fall back to a rule-based/lexicon scorer so the bot never blocks on the LLM.
- Refresh the free-model roster at startup and every ~6 hours from GET /api/v1/models (no key needed): filter pricing.prompt=='0' && pricing.completion=='0', id endswith ':free', modality text->text, 'response_format' in supported_parameters; then check /api/v1/models/{id}/endpoints and skip anything with status<0 or uptime_last_30m<95. The free list changed by several models per month in 2026.
- Treat all free-tier prompts as public: OpenRouter free endpoints generally require the 'may train'/'may publish prompts' toggles to be on, Gemini free 'Content used to improve our products: Yes', Mistral Experiment trains by default. Never place API keys, account identifiers, or anything you would not post publicly in prompts. For paper trading this is acceptable; document it in the PRD as an explicit accepted risk.
- Poll GET https://openrouter.ai/api/v1/key once at startup to assert is_free_tier is false after the $10 purchase (i.e. the 1,000/day tier is active) and to detect key expiry; do not use its deprecated rate_limit object for quota logic.
- Design for two cadences: a cheap 'has anything new happened' gate (RSS/news API diff, no LLM) every 60s, and an LLM call only when new TSLA-relevant headlines exist. Realistic news flow on TSLA is far below one headline per minute for most of the day, so this alone typically cuts LLM calls by 60-80% and keeps you inside 1,000/day even with extended hours.
- Persist the quota ledger (SQLite/JSON) so restarts mid-day do not reset the counters and blow through OpenRouter's rolling-window cap; store the last observed X-RateLimit-Reset per provider and refuse to call before it.
- Use non-streaming requests: mid-stream errors on OpenRouter arrive as HTTP 200 with finish_reason 'error', which complicates retry/budget accounting for no benefit on 200-token answers.

---

## Edge cases

See `../edge-cases.md` for handling and tests.

- Daily free cap exhausted early (e.g. a news burst at the open uses 20 RPM x a few minutes): bot must switch to non-LLM scoring for the rest of the window and NOT keep hammering — 429s reportedly still count toward the quota.
- Account-wide vs per-model confusion: rotating through 18 :free models yields zero extra OpenRouter quota; only different PROVIDERS (Groq, Cloudflare, Mistral, Gemini) add budget.
- A :free model disappears or is renamed between roster refreshes -> 404 not_found / 400 invalid model; refresh roster and continue.
- A free model's single provider endpoint goes down (status -2 / low uptime): 502 provider_unavailable or 503 — there is no second provider to fall back to for that model; move to the next model.
- Privacy toggles reset or too strict: every :free call returns 404 'No endpoints available matching your guardrail restrictions and data policy' — surface a clear operator alert rather than treating it as a transient error.
- Free model silently ignores response_format (unsupported param) and returns prose -> JSON parse failure; handle with schema validation + retry-on-another-model + rule-based fallback.
- Reasoning models burn 30-120s and thousands of output tokens on a trivial classification -> set max_tokens, disable/lower reasoning, and enforce a client-side timeout (e.g. 25s) so a 1-minute cadence does not stack requests.
- Rate-limit window semantics unknown (rolling vs UTC-midnight): if the bot assumes midnight reset it may start the trading day with an already-exhausted quota; honour X-RateLimit-Reset instead.
- 402 on free models because balance went negative (a paid model slipped through a fallback array, or a BYOK/paid call happened): hard-stop all OpenRouter calls and alert; max_price guard prevents this.
- Groq: per-model 200K tokens/day is hit long before 1,000 RPD with 1,500-token prompts; ledger must count tokens from response.usage, not just requests.
- Cloudflare: neuron cost is asymmetric (output tokens cost 3-8x input) — a verbose answer can consume the day's 10,000 neurons quickly; cap max_tokens.
- Mistral/Gemini free tiers train on data by default — a compliance edge case if the operator later adds proprietary signals to the prompt.
- Provider quietly changes free limits (OpenRouter cut 200->50/day in 2025; Cerebras replaced free tier with a $5 trial in 2026; GitHub Models retired): hard-coded numbers go stale; keep limits in config and read live headers.
- Clock skew / DST: schedule and quota windows should use UTC internally; market hours converted from America/New_York.
- Weekend/holiday behaviour: free quota still ticks; decide whether to spend it on backtests/summaries or idle.
- Mid-stream SSE error (HTTP 200 + finish_reason 'error') if streaming is ever enabled — must be detected or the bot will parse a truncated answer.
- Concurrency: two bot processes (or a retry racing a timeout) can double-spend the 20 RPM/50 RPD budget; make the ledger a single-writer lock.

---

## Unresolved

- Whether OpenRouter's free daily cap is a rolling 24h window or resets at a fixed UTC time — docs are silent; third-party claim of rolling window is low confidence. Confirm by observing X-RateLimit-Reset on a real 429 from a key (needs an API key; do it in a throwaway session).
- Exact names and default states of the OpenRouter free-model privacy toggles ('Free endpoints that may train on request data' / '... may publish prompts') — the official help article (openrouter.zendesk.com/hc/en-us/articles/51690904755227) returned HTTP 403; confirm in Settings -> Privacy on the account.
- Whether any :free OpenRouter endpoint is ZDR / non-training — check GET https://openrouter.ai/api/v1/endpoints/zdr and the per-model endpoint 'training' flags on openrouter.ai model pages.
- Whether the OpenRouter chat response carries a top-level 'provider' field (widely observed) — the OpenAPI schema lists only openrouter_metadata (via 'X-OpenRouter-Metadata: enabled'); confirm with one live call.
- Gemini free-tier RPM/RPD per model — Google removed the public table (rate-limits page now says view in AI Studio); third-party snapshots conflict (100 vs 250 vs 1,500 RPD). Confirm at https://aistudio.google.com/rate-limit for your project.
- Groq free-plan limits for llama-3.3-70b-versatile and llama-3.1-8b-instant — still listed as production models but absent from the fetched Free-plan table; and whether the Free plan requires a payment card. Confirm on https://console.groq.com/settings/limits after signup.
- Mistral Experiment tier exact numbers (1 RPS / 500K TPM / 1B tokens-month) and training-by-default terms — both official help articles 404'd; confirm at https://admin.mistral.ai/plateforme/limits and the console Privacy menu.
- Whether Cloudflare Workers AI's OpenAI-compatible endpoint and free 10,000 neurons/day are available on a Workers Free plan with no card on file — pricing page implies yes; confirm on signup.
- Hugging Face free-tier request rate limits (RPM) — not documented on the pricing page; only the $0.10/month credit is stated.
- OpenRouter's maximum length for the 'models' fallback array — not documented on the model-fallbacks page.
- Whether Gemma-4 :free models on OpenRouter (served by 'Google AI Studio') draw on Google's own free-tier quota or on OpenRouter's — unclear; observe 429 sources in practice.
