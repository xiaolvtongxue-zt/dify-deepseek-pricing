# Build and verify DeepSeek Pricing

Use Python 3.12, Dify Plugin CLI 0.6.17 and a clean build directory outside the source tree. The provider retains the upstream dependency pins including dify-plugin 0.10.2. Run from the source directory with the virtual environment active.

```sh
python -m pip install -r requirements.txt pytest
python -B -c 'import dify_plugin, pytest; raise SystemExit(pytest.main(["-q", "-m", "not live", "tests"]))'
dify plugin package . -o ../deepseek_pricing-0.1.1.difypkg
python -B tools/check_package.py ../deepseek_pricing-0.1.1.difypkg
python -B -m zipfile -e ../deepseek_pricing-0.1.1.difypkg ../unpacked
python -B tools/smoke.py ../unpacked
python -B tools/check_prices.py ../unpacked
```

The default offline suite injects synthetic model responses. The 34 opt-in live cases from upstream can incur charges and require RUN_DEEPSEEK_LIVE and DEEPSEEK_API_KEY. The SDK smoke test starts a local process and a loopback HTTP fixture. The last command accesses only public Markdown rate documents. If rates change, compare the update with the official schedule, update models/rates.py and adjust expected examples and tests. Check the holiday calendar separately each year.

For a signed package, use Dify CLI signature verification against the trusted community public key and pass --signed to the archive checker. Do not run a package of uncertain origin.

## Upstream baseline

StreamResponse in models/llm/_stream.py observes SSE frames, validates termination and merges terminal billing fields. Test split and inline terminal counts, metadata-only trailers, conflicts, tool fragments and early cancellation. Keep final pricing separate from partial or rolling usage.

- [Dify Marketplace DeepSeek](https://marketplace.dify.ai/plugin/langgenius/deepseek) at [0.0.29](https://github.com/langgenius/dify-official-plugins/tree/650e82be5e09/models/deepseek)
- Identifier `langgenius/deepseek:0.0.29@8aff4576395a45520e0637a2c46226c742e188a56ff3b85045357fbe551277d0`
- SHA-256 of the upstream signed archive `9b56c925597a7fd93d17188a4bbfe49c5a99c716122b269065c3caacf31c4465`
- Upstream model and parameter logic lives in models/llm/llm.py. The pricing hooks start a refresh, retain final response usage, normalize invalid counters before SDK parsing, and replace only the monetary fields after parsing. Keep upstream metadata and thinking behavior intact.
- Recheck response shapes, model IDs, endpoint defaults, credentials and the SDK final chunk call signature on upgrades. Retain this provider identity and option names. Review the official signature on each new upstream archive. Never copy its verification file into the derivative.
