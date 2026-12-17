"""Public rate documents and refresh policy. Rows are synthetic test fixtures."""

import pytest

from models.catalog import parse_catalog
from models.rates import BUNDLED

ZH = """| 模型 | 模型 | 模型 | deepseek-flash(1) | deepseek-v4-pro |
| 价格(2) | 百万tokens输入 / （缓存命中） | 空闲时段 | 0.02元 | 0.15元 |
| 价格(2) | 百万tokens输入 / （缓存命中） | 高峰时段 | 0.04元 | 0.30元 |
| 价格(2) | 百万tokens输入 / （缓存未命中） | 空闲时段 | 1元 | 4.5元 |
| 价格(2) | 百万tokens输入 / （缓存未命中） | 高峰时段 | 2元 | 9.0元 |
| 价格(2) | 百万tokens输出 | 空闲时段 | 4元 | 13.5元 |
| 价格(2) | 百万tokens输出 | 高峰时段 | 8元 | 27元 |
北京时间周一至周五（不含中国法定节假日）9:00 - 12:00、14:00 - 18:00 为高峰时段
"""

EN = """| MODEL | MODEL | MODEL | deepseek-v4-pro | deepseek-flash(1) |
| PRICING(2) | 1M INPUT TOKENS / (CACHE HIT) | OFF-PEAK | $0.022 | $0.003 |
| PRICING(2) | 1M INPUT TOKENS / (CACHE HIT) | PEAK | $0.044 | $0.006 |
| PRICING(2) | 1M INPUT TOKENS / (CACHE MISS) | OFF-PEAK | $0.66 | $0.15 |
| PRICING(2) | 1M INPUT TOKENS / (CACHE MISS) | PEAK | $1.32 | $0.3 |
| PRICING(2) | 1M OUTPUT TOKENS | OFF-PEAK | $1.98 | $0.6 |
| PRICING(2) | 1M OUTPUT TOKENS | PEAK | $3.96 | $1.2 |
Peak hours are 01:00 - 04:00 and 06:00 - 10:00 UTC, Monday through Friday, excluding Chinese public holidays.
"""


@pytest.mark.parametrize(("currency", "text"), [("RMB", ZH), ("USD", EN)])
def test_published_schedule_is_resolved_by_names_not_column_order(currency, text):
    assert parse_catalog(text, currency).rates == BUNDLED[currency].rates


@pytest.mark.parametrize(
    "bad",
    [
        ZH.replace("0.04元", "0.04$"),
        ZH.replace("0.04元", "NaN元"),
        ZH.replace("0.04元", "-0.04元"),
        ZH.replace("0.04元", "0.02元"),
        ZH.replace("百万tokens", "千tokens"),
        ZH.replace("9:00", "8:00"),
        ZH.replace("deepseek-v4-pro", "deepseek-new"),
        ZH + ZH.splitlines()[1],
        ZH.replace("高峰时段", "周末"),
        ZH.replace("4.5元", "4.5"),
        "<html>Access denied</html>",
        EN,
    ],
)
def test_reject_ambiguous_or_incomplete_price_book(bad):
    with pytest.raises(ValueError):
        parse_catalog(bad, "RMB")


def test_catalog_refresh_keeps_last_good_copy_and_retries_after_failure(caplog):
    from models.catalog import Catalog

    now = [0]
    documents = iter(
        [
            ZH.replace("4元 | 13.5", "5元 | 13.5").replace("8元 | 27", "10元 | 27"),
            "<html>maintenance</html>",
            ZH,
        ]
    )

    def fetch(currency):
        assert currency == "RMB"
        return next(documents)

    catalog = Catalog(fetch=fetch, clock=lambda: now[0])
    task = catalog.schedule("RMB")
    assert catalog.current("RMB").version.startswith("bundled-")
    assert catalog.schedule("RMB") is None
    task.get(timeout=2)
    online = catalog.current("RMB")
    assert online.rates["deepseek-flash", "peak"].output == 10
    assert catalog.current("USD").version.startswith("bundled-")
    now[0] = 86399
    assert catalog.schedule("RMB") is None
    now[0] += 1
    catalog.schedule("RMB").get(timeout=2)
    assert "refresh_failed" in caplog.text and "maintenance" not in caplog.text
    assert catalog.current("RMB") == online
    now[0] += 299
    assert catalog.schedule("RMB") is None
    now[0] += 1
    catalog.schedule("RMB").get(timeout=2)
    assert catalog.current("RMB").rates["deepseek-flash", "peak"].output == 8
