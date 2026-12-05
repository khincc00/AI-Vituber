import os
import sys
import asyncio

from loguru import logger

# Add project root to path to enable imports
project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, project_root)

from src.open_llm_vtuber.live.tiktok_live import TikTokLivePlatform  # noqa: E402
from src.open_llm_vtuber.config_manager.utils import read_yaml, validate_config  # noqa: E402


async def main():
    """
    Run the TikTok Live client.
    Reads comments and joins from a TikTok live and forwards them to the VTuber.
    Start the VTuber server first (uv run run_server.py).
    """
    logger.info("Starting TikTok Live platform client")
    config = validate_config(read_yaml(os.path.join(project_root, "conf.yaml")))
    tiktok_config = config.live_config.tiktok_live

    if not tiktok_config.username.strip():
        logger.error(
            "No TikTok username set. Fill in live_config.tiktok_live.username in conf.yaml."
        )
        return

    platform = TikTokLivePlatform(
        username=tiktok_config.username,
        greet_interval_seconds=tiktok_config.greet_interval_seconds,
        max_comment_age_seconds=tiktok_config.max_comment_age_seconds,
        max_pending_comments=tiktok_config.max_pending_comments,
    )
    await platform.run()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("Stopped by user")
