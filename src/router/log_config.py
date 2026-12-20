"""
DeepNoise Router Audit Logger.
Configures the shared DeepNoiseRouter file + console logger used across
the router package modules.
"""
import os
import logging
from logging.handlers import RotatingFileHandler


# Configure file + console logger for routing audit
logger = logging.getLogger("DeepNoiseRouter")
if not logger.handlers:
    logger.setLevel(logging.INFO)
    try:
        appdata_dir = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "DeepNoise")
        os.makedirs(appdata_dir, exist_ok=True)
        log_file = os.path.join(appdata_dir, "deepnoise.log")
        fh = RotatingFileHandler(log_file, maxBytes=2 * 1024 * 1024, backupCount=2, encoding="utf-8")
        fh.setFormatter(logging.Formatter("[%(asctime)s] [%(levelname)s] [ROUTER] %(message)s"))
        logger.addHandler(fh)
    except Exception:
        pass
    sh = logging.StreamHandler()
    sh.setFormatter(logging.Formatter("[ROUTER] %(message)s"))
    logger.addHandler(sh)
