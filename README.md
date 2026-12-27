# DeepSeek Pricing

[Simplified Chinese](readme/README_zh_Hans.md) · [Source code](https://github.com/xiaolvtongxue-zt/dify-deepseek-pricing) · [Report an issue](https://github.com/xiaolvtongxue-zt/dify-deepseek-pricing/issues) · [Contact](mailto:2240560729@qq.com)

Independent Dify model provider based on [langgenius/deepseek 0.0.29](https://marketplace.dify.ai/plugin/langgenius/deepseek). It reports input, output and total costs through native Dify LLM usage. It can coexist with the original provider.

> **No currency conversion.** Select the public RMB (default) or USD price list for your account. Valid endpoint amounts retain their original currency. Some Dify versions [always label monitoring totals as USD](https://github.com/langgenius/dify/blob/1.15.0/api/controllers/console/app/statistic.py#L310-L374). For instance, RMB 0.001232 may appear as $0.001232. Mixed-currency sums cannot be reconciled directly. Check the node's `usage.currency` and `usage.total_price`. DeepSeek billing records take precedence over these estimates.

## Upgrading from 0.1.0

The provider ID, four model IDs, seven credential fields, prices and refresh policy are unchanged. The plugin retains terminal usage and cache details across empty or metadata-only trailers. It combines complementary fields and settles once. Conflicting final counts or prices leave the answer available without a quote. Look for `conflicting_usage` in plugin logs.

Text streams can end with a finish reason, a complete standalone usage packet, or [DONE] after a choice. Streaming tools require an explicit successful finish and complete arguments. Truncated streams raise an error before tools or final charges are returned. Text already displayed may remain visible. The endpoint may still bill for interrupted requests.

## Setup

1. Install a trusted package in Dify. Self-hosted instances may require a [trusted third-party signature](https://docs.dify.ai/en/develop-plugin/publishing/standards/third-party-signature-verification).
2. Under Model Provider, choose **DeepSeek Pricing** and enter a [DeepSeek API key](https://platform.deepseek.com/api_keys). The default endpoint is `https://api.deepseek.com`. Validation sends a small, potentially billable request. Only give trusted endpoints your key.
3. Select this provider in the intended model nodes. Check thinking and other parameters before switching. The original plugin keeps its bindings and credentials. No past calls are repriced.
4. Inspect node usage and verify application totals with a published chat or API request. Dify 1.15.0 excludes debug runs from monitoring and may round small amounts.

Supports `deepseek-flash` with vision, `deepseek-v4-pro`, and the older `deepseek-v4-flash` and `deepseek-v4-flash-vision-exp` IDs at Flash rates. Retains streaming, [thinking](https://api-docs.deepseek.com/guides/thinking_mode/), function calls, built-in web tools and user ID isolation settings. Optional app ID headers and end-user forwarding default to off. Web tool results contribute tokens. Standalone API charges are outside this plugin's scope.

## How prices are calculated

- In automatic mode only the official HTTPS endpoint and its /v1 path use the public rates. Gateways can opt in to those rates. Disabled mode suppresses all pricing. With usable counts, consistent explicit `usage.total_price` / `currency` or `usage.cost` / `cost_currency` values take priority in either enabled mode. RMB, CNY and USD are supported. A total without a breakdown leaves the two charge components at zero.
- For each completed response, price cache hits, cache misses and output separately per million tokens. The input unit price is the weighted average. Reasoning is included in output. The final stream usage is counted once. Missing or inconsistent usage can leave zero cost. Search the plugin logs for `deepseek_pricing` to distinguish unpriced calls from free requests.
- Flash with 800 cached input, 200 uncached input and 100 output tokens costs RMB 0.001232 at peak and RMB 0.000616 off peak using the bundled 2026-12-17 prices.
- Each process refreshes the selected [RMB](https://api-docs.deepseek.com/zh-cn/quick_start/pricing.md) or [USD](https://api-docs.deepseek.com/quick_start/pricing.md) document asynchronously on the first eligible call and after 24 hours on demand. A failed refresh retains the last valid in-memory copy and permits retry after five minutes. Cold starts use bundled prices until refreshed. Bundled-only mode never fetches rates.
- Use the response creation timestamp or request start time, Beijing time. [Peak hours](https://api-docs.deepseek.com/quick_start/pricing/) are Monday through Friday 09:00–12:00 and 14:00–18:00, excluding weekends and published holiday breaks. The calendar covers [2026](https://www.beijing.gov.cn/zhengce/zhengcefagui/202511/t20251104_4258873.html) and [2027](https://www.forestry.gov.cn/lyj/1/szxx/20261105/695102.html). For uncovered years potential peak periods remain unpriced pending a calendar update. Check official billing at time boundaries.

See [privacy](PRIVACY.md) and [attribution](NOTICE).
