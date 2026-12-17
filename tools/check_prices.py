"""Check public price documents from a trusted plugin directory without invoking any model."""

import argparse
import sys
from pathlib import Path

import dify_plugin  # noqa: F401 - enable the same gevent patches as the plugin


def check(directory):
    sys.path.insert(0, str(directory.resolve()))
    from models.catalog import catalog
    from models.rates import BUNDLED

    tasks = [(currency, catalog.schedule(currency)) for currency in BUNDLED]
    for currency, task in tasks:
        task.get(timeout=15)
        book = catalog.current(currency)
        if not book.version.startswith("online-"):
            raise RuntimeError(f"Could not validate a live price table for {currency}")
        print(currency, book.version, "rates per million tokens", book.rates)
        if book.rates != BUNDLED[currency].rates:
            raise RuntimeError(f"Review bundled {currency} rates against the updated schedule")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    check(parser.parse_args().directory)
