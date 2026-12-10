"""Runtime settings loaded from environment variables (or a local .env file)."""

import os
from dataclasses import dataclass

try:
    from dotenv import load_dotenv
except ImportError:  # python-dotenv is optional
    def load_dotenv(*_args, **_kwargs):
        return False


@dataclass(frozen=True)
class Settings:
    device_host: str
    device_port: int
    device_username: str
    device_password: str
    webex_token: str
    webex_room_id: str

    @property
    def webex_enabled(self) -> bool:
        return bool(self.webex_token and self.webex_room_id)


def load_settings() -> Settings:
    """Read settings from the environment. Secrets never live in the code."""
    load_dotenv()
    return Settings(
        device_host=os.getenv("DEVICE_HOST", "devnetsandboxiosxe.cisco.com"),
        device_port=int(os.getenv("DEVICE_PORT", "830")),
        device_username=os.getenv("DEVICE_USERNAME", ""),
        device_password=os.getenv("DEVICE_PASSWORD", ""),
        webex_token=os.getenv("WEBEX_BOT_TOKEN", ""),
        webex_room_id=os.getenv("WEBEX_ROOM_ID", ""),
    )
