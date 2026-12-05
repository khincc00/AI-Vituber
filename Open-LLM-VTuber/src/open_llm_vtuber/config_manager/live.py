from pydantic import Field
from typing import Dict, ClassVar, List
from .i18n import I18nMixin, Description


class BiliBiliLiveConfig(I18nMixin):
    """Configuration for BiliBili Live platform."""

    room_ids: List[int] = Field([], alias="room_ids")
    sessdata: str = Field("", alias="sessdata")

    DESCRIPTIONS: ClassVar[Dict[str, Description]] = {
        "room_ids": Description(
            en="List of BiliBili live room IDs to monitor", zh="要监控的B站直播间ID列表"
        ),
        "sessdata": Description(
            en="SESSDATA cookie value for authenticated requests (optional)",
            zh="用于认证请求的SESSDATA cookie值（可选）",
        ),
    }


class TikTokLiveConfig(I18nMixin):
    """Configuration for TikTok Live platform."""

    username: str = Field("", alias="username")
    greet_interval_seconds: float = Field(15.0, alias="greet_interval_seconds")
    max_comment_age_seconds: float = Field(0.0, alias="max_comment_age_seconds")
    max_pending_comments: int = Field(0, alias="max_pending_comments")
    proactive_idle_seconds: int = Field(15, alias="proactive_idle_seconds")
    live_page_mic: bool = Field(False, alias="live_page_mic")

    DESCRIPTIONS: ClassVar[Dict[str, Description]] = {
        "username": Description(
            en="TikTok username (without @) whose live stream to monitor",
            zh="要监控直播的 TikTok 用户名（不带 @）",
        ),
        "greet_interval_seconds": Description(
            en="Seconds between greetings for viewers who joined (joins are batched)",
            zh="欢迎新观众的间隔秒数（进场观众会合并欢迎）",
        ),
        "max_comment_age_seconds": Description(
            en="Comments waiting longer than this are skipped (0 = no limit, every comment is answered)",
            zh="等待超过该秒数的评论会被跳过（不读旧评论）",
        ),
        "max_pending_comments": Description(
            en="Only the newest N waiting comments are kept (0 = no limit)",
            zh="只保留最新的 N 条待回复评论，较旧的会被跳过",
        ),
        "live_page_mic": Description(
            en="Auto-start the microphone on the /live page (off avoids the AI hearing itself)",
            zh="在 /live 页面自动开启麦克风（关闭可避免 AI 听到自己的声音）",
        ),
        "proactive_idle_seconds": Description(
            en="The /live avatar page speaks on its own after this many quiet seconds (0 = off)",
            zh="/live 页面在安静多少秒后主动说话（0 = 关闭）",
        ),
    }


class LiveConfig(I18nMixin):
    """Configuration for live streaming platforms integration."""

    bilibili_live: BiliBiliLiveConfig = Field(
        BiliBiliLiveConfig(), alias="bilibili_live"
    )
    tiktok_live: TikTokLiveConfig = Field(TikTokLiveConfig(), alias="tiktok_live")

    DESCRIPTIONS: ClassVar[Dict[str, Description]] = {
        "bilibili_live": Description(
            en="Configuration for BiliBili Live platform", zh="B站直播平台配置"
        ),
        "tiktok_live": Description(
            en="Configuration for TikTok Live platform", zh="TikTok 直播平台配置"
        ),
    }
