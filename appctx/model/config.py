"""Azure settings. Environment first, then a git-ignored azure.env. The key is never printed or logged."""
from dataclasses import dataclass, field
import os
from pathlib import Path

NAMES = ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_DEPLOYMENT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_API_VERSION",
         "AZURE_OPENAI_REASONING_EFFORT", "AZURE_OPENAI_MAX_OUTPUT_TOKENS", "AZURE_OPENAI_TIMEOUT",
         "AZURE_OPENAI_VISION_DEPLOYMENT")
DEFAULT_VERSION = "2024-08-01-preview"


@dataclass
class AzureConfig:
    endpoint: str = ""
    deployment: str = ""
    api_key: str = field(default="", repr=False)
    api_version: str = DEFAULT_VERSION
    reasoning_effort: str = ""
    max_output_tokens: int = 16000
    timeout: int = 600
    vision_deployment: str = ""      # optional: the deployment that reads pictures; the main deployment when empty

    def __repr__(self):
        return f"AzureConfig(endpoint={self.endpoint!r}, deployment={self.deployment!r}, api_key=<redacted>)"

    def redact(self, text):
        return str(text).replace(self.api_key, "<redacted>") if self.api_key else str(text)

    @property
    def complete(self):
        return bool(self.endpoint and self.deployment and self.api_key)


def parse_env_file(path):
    values = {}
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip("'\"")
    return values


def load_config(root=None, env_file=None):
    """Read settings. The azure.env file is opened only when this function is called for a live run."""
    values = {name: os.environ[name] for name in NAMES if os.environ.get(name)}
    path = Path(env_file) if env_file else Path(root or Path.cwd()) / "azure.env"
    if path.is_file():
        for key, value in parse_env_file(path).items():
            values.setdefault(key, value)
    if os.environ.get(NAMES[7]) == "main":      # set to 'main' to read pictures with the main deployment for one run
        values[NAMES[7]] = ""
    def whole(name, default):
        try:
            return max(1, int(values.get(name, "")))
        except ValueError:
            return default
    return AzureConfig(values.get(NAMES[0], "").rstrip("/"), values.get(NAMES[1], ""), values.get(NAMES[2], ""),
                       values.get(NAMES[3]) or DEFAULT_VERSION, values.get(NAMES[4], ""),
                       whole(NAMES[5], 16000), whole(NAMES[6], 600), values.get(NAMES[7], ""))


def deployment_name(root, data_dir):
    """The deployment that keys replay-mode cache lookups: the recorded one, else the configured one."""
    recorded = Path(data_dir) / "cache" / "_deployment.txt"
    if recorded.is_file():
        return recorded.read_text(encoding="utf-8").strip()
    return os.environ.get("AZURE_OPENAI_DEPLOYMENT", "")
