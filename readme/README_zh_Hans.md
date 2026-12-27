# DeepSeek Pricing · 自动计价增强版

[项目源码](https://github.com/xiaolvtongxue-zt/dify-deepseek-pricing) · [反馈问题](https://github.com/xiaolvtongxue-zt/dify-deepseek-pricing/issues) · [联系作者](mailto:2240560729@qq.com)

这是基于 [Dify 官方 DeepSeek 0.0.29](https://marketplace.dify.ai/plugin/langgenius/deepseek) 开发的独立社区供应商。它将单次调用的输入费用、输出费用、总金额和币种写入 Dify 原生 `usage`，保留原版的 Chat Completions、思考模式、工具调用、流式输出和 Flash 视觉能力。可与原版并存。

> **保留原币，不换汇。** 默认按人民币（RMB）价表估算。美元账户请选择 USD 官方价表。若接口返回可验证的金额和币种，插件沿用原币种。部分 Dify 版本的监测页会固定显示美元符号。例如，人民币 0.001232 元可能被标成 $0.001232，数值未换算。不同币种混合汇总无法直接用于对账。请查看节点的 `usage.currency` 和 `usage.total_price`，实际扣款以 DeepSeek 账单为准。[Dify 1.15.0 统计实现](https://github.com/langgenius/dify/blob/1.15.0/api/controllers/console/app/statistic.py#L310-L374)

## 从 0.1.0 升级

供应商标识、4 个模型 ID、7 个凭据字段、单价与刷新策略保持不变。网关在有效用量后追加空包或仅含工具统计的尾包时，插件保留原用量和缓存明细。互补字段可以合并，重复用量只结算一次。末包计数或金额相互冲突时保留正文，停止报价并记录 `conflicting_usage`。

文本流可以用结束原因、完整的独立用量包或内容块之后的 `[DONE]` 结束。流式工具调用还需要明确的成功结束原因和完整参数。异常断流时不交付工具或最终费用，已输出的文字仍可能可见。服务端仍可能对已经生成的内容计费。

## 接入

1. 在 Dify 的插件管理中通过本地文件安装。如果实例要求验证第三方签名，所用安装包须由该实例信任的发布者签名。请保留签名校验。[第三方签名说明](https://docs.dify.ai/en/develop-plugin/publishing/standards/third-party-signature-verification)
2. 在「模型供应商」里找到 **DeepSeek 自动计价增强版**，填入 [DeepSeek API Key](https://platform.deepseek.com/api_keys)。使用官方人民币账户时其余选项可保持默认。保存凭据会向配置的端点发送验证请求，可能产生少量费用。
3. 在目标应用的每个相关模型节点选择本供应商及原模型，核对思考开关和模型参数。原版的密钥、节点绑定和历史费用不会自动迁移。可通过重新选择原供应商回退。
4. 在节点运行详情检查 `usage`。验证应用监测金额请使用正式聊天或 API 调用。Dify 1.15.0 的监测统计排除了调试预览。小额费用可能因显示精度舍入。

| 选项 | 默认值 | 作用 |
| --- | --- | --- |
| API Base URL | https://api.deepseek.com | 也识别官方 /v1 路径。自定义地址会收到模型请求及密钥，只填可信端点。 |
| 计价方式 | 自动 | 优先保留明确的上游金额。仅给官方地址套用价表。网关可显式选择套用官方价表，或关闭全部计价。 |
| 官方价表币种 | RMB | RMB 和 USD 各自读取官方公开定价，不查询余额或汇率。 |
| 价表更新 | 自动 | 首次符合条件的调用触发后台刷新，以后每隔 24 小时在下一次调用时刷新。可选仅内置价表。 |
| 附加 App ID、发送终端用户 ID | 均关闭 | 沿用上游开关。启用终端用户 ID 会隔离提示词缓存，可能提高输入成本。 |

## 价格与用量

- 支持 `deepseek-flash`、`deepseek-v4-pro` 及两个旧名称 `deepseek-v4-flash`、`deepseek-v4-flash-vision-exp`。旧名称按 Flash 计价。仅处理本插件发出的 Chat Completions 请求。
- 读取[人民币价表](https://api-docs.deepseek.com/zh-cn/quick_start/pricing.md)或[美元价表](https://api-docs.deepseek.com/quick_start/pricing.md)。按缓存命中、未命中和输出分别乘以每百万 Token 价格，再除以 1,000,000。Dify 只提供一个输入单价，插件按本次缓存比例折算。思考 Token 已包含在输出内，不重复计费。
- 示例按 2026-12-17 内置人民币价格计算。Flash 高峰时段输入 1,000 Token，其中 800 命中、200 未命中，输出 100 Token。输入 0.000432 元、输出 0.000800 元，合计 **0.001232 元**。空闲时段合计 **0.000616 元**。
- 按响应 `created` 判断时段，缺失时取调用开始时间。按[官方规则](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)使用北京时间周一至周五 09:00 至 12:00、14:00 至 18:00，含起点、不含终点。周末全天按空闲计算，含周末调休上班日。假期按国务院公布的 [2026 年](https://www.beijing.gov.cn/zhengce/zhengcefagui/202511/t20251104_4258873.html)和 [2027 年](https://www.forestry.gov.cn/lyj/1/szxx/20261105/695102.html)放假区间处理。日历与价格分开维护。未覆盖年份的工作日候选高峰时段会记录 `calendar_unavailable`，需要更新插件。跨时段或假期边界以平台实际结算为准。
- 服务端联网工具返回的上下文计入模型 Token。不另加独立 Search、Fetch、OCR、语音等接口费用。详情见[官方计费说明](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)。
- [思考模式](https://api-docs.deepseek.com/zh-cn/guides/thinking_mode/)默认开启，支持 low、high、max。客户端函数与联网工具、安全检查增强或标题生成组合使用时，上游会启用思考模式。模型参数及工具行为继承自 0.0.29。

## 费用来源与异常

- 普通响应读取 `usage`，流式只采用终止块或独立的最终用量块。以服务端实际计数为准。缓存明细支持 `prompt_cache_hit_tokens`、`prompt_cache_miss_tokens` 和 `prompt_tokens_details.cached_tokens`，可由输入总量与其中一项推得另一项。
- 网关扩展可提供 `total_price` 和 `currency`，或 `cost` 和 `cost_currency`（也接受 `currency`）。要求有效 Token 计数与非负金额，支持 RMB、CNY、USD。仅有明确总额时保留总额，未提供的分项显示为零。DeepSeek 公共接口并未保证返回金额。
- 刷新过程不阻塞推理。每个插件进程分别缓存两份价表，校验失败沿用上次有效值，5 分钟后可重试。首次刷新完成前或进程重启后使用 2026-12-17 内置价表。离线模式不读取在线缓存。若价格结构、时段或折扣规则发生变化，须复核更新。
- 计价失败不中断模型回答。用量不足、缓存明细冲突、计价关闭或中转地址未选用官方价表时，原生金额可能显示为零。零值不能作为免费凭据。可在插件日志中搜索 `deepseek_pricing`，根据 `status`、`source`、`window` 与缓存用量排查。日志可见性取决于宿主日志级别。
