"""DeepSeek Pricing entry point with structured SDK logging."""

import logging

from dify_plugin import DifyPluginEnv, Plugin
from dify_plugin.config.logger_format import plugin_logger_handler

for module in ("models.catalog", "models.pricing"):
    logger = logging.getLogger(module)
    logger.setLevel(logging.INFO)
    logger.addHandler(plugin_logger_handler)
    logger.propagate = False

plugin = Plugin(DifyPluginEnv())

if __name__ == "__main__":
    plugin.run()
