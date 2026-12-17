# Privacy · 数据处理

Model calls and credential validation send the configured key and request data to the selected API endpoint. This may include prompts, conversation history, images, tool data and, if enabled, user IDs and app headers. Verify any custom gateway before use. See [DeepSeek](https://www.deepseek.com/) for provider terms.

Automatic price refresh makes a separate HTTPS GET request to the public pricing page on api-docs.deepseek.com for the selected currency. No API key, prompt, response, user ID or app ID is added to this request. Select bundled rates only to disable it. The plugin makes no balance queries and performs no currency conversion.

Only public rates are cached in process memory. Pricing logs use the model, aggregate counts, rate source, time window, status, cost and currency. The pricing code does not log keys or prompt contents. A gateway may include request details in errors passed to the host. The host and upstream endpoint control their own logging and retention. Direct privacy questions to the [maintainer](mailto:2240560729@qq.com) and omit keys and private content.

模型请求及凭据检查会向配置的服务地址发送密钥和必要的请求内容。启用可选参数后可能包含用户 ID 或应用请求头。请确认自定义地址可信。在线更新只向 DeepSeek 官方文档站请求公开价表，不附带密钥、对话或用户信息。离线选项可关闭该请求。

插件仅在进程内缓存公开费率。计价日志包含模型、用量、计价来源、时段、状态及金额币种，不记录密钥或对话正文。宿主平台及上游服务的日志和保留期限由相应系统负责。
