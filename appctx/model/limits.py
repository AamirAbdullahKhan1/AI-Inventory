"""Per-run limits, hard ceilings, the per-session cap and optional prices.

Ceilings and prices come from the environment or the APPCTX_* lines of azure.env. Only those lines are read here, never the key.
The UI and CLI may lower a limit; nothing can raise it above its ceiling.
"""
from dataclasses import dataclass
import os
from pathlib import Path

DEFAULTS = {"calls": 400, "input_tokens": 3_000_000, "output_tokens": 400_000}
CEILINGS = {"calls": 1000, "input_tokens": 8_000_000, "output_tokens": 1_000_000}
SESSION_INPUT_LIMIT = 20_000_000
NAMES = {"calls": "APPCTX_MAX_CALLS", "input_tokens": "APPCTX_MAX_INPUT_TOKENS", "output_tokens": "APPCTX_MAX_OUTPUT_TOKENS"}
PRICES = ("APPCTX_PRICE_INPUT_PER_1M", "APPCTX_PRICE_OUTPUT_PER_1M")


@dataclass
class Limits:
    ceilings: dict
    price_input: float | None = None
    price_output: float | None = None

    def defaults(self):
        return {k: min(DEFAULTS[k], self.ceilings[k]) for k in DEFAULTS}

    def resolve(self, calls=None, input_tokens=None, output_tokens=None):
        """Requested values clamped to the ceilings. Returns (limits, notes about anything that was lowered)."""
        out, notes = self.defaults(), []
        for key, wanted in (("calls", calls), ("input_tokens", input_tokens), ("output_tokens", output_tokens)):
            if wanted is None:
                continue
            wanted = int(wanted)
            if wanted <= 0:
                raise ValueError(f"{key} limit must be positive")
            if wanted > self.ceilings[key]:
                notes.append(f"{key} limit lowered from {wanted:,} to the ceiling {self.ceilings[key]:,}")
                wanted = self.ceilings[key]
            out[key] = wanted
        return out, notes

    @property
    def priced(self):
        return self.price_input is not None and self.price_output is not None

    def cost(self, input_tokens, output_tokens):
        if not self.priced:
            return None
        return round(input_tokens / 1e6 * self.price_input + output_tokens / 1e6 * self.price_output, 4)


def number(text, cast):
    try:
        return cast(str(text).strip())
    except ValueError:
        return None


def load_limits(root=None, env_file=None):
    values = {name: os.environ[name] for name in [*NAMES.values(), *PRICES] if os.environ.get(name)}
    path = Path(env_file) if env_file else Path(root or Path.cwd()) / "azure.env"
    if path.is_file():
        from .config import parse_env_file
        for key, value in parse_env_file(path).items():
            if key.startswith("APPCTX_"):
                values.setdefault(key, value)
    ceilings = {}
    for key, name in NAMES.items():
        parsed = number(values.get(name, ""), int)
        ceilings[key] = parsed if parsed and parsed > 0 else CEILINGS[key]
    return Limits(ceilings, number(values.get(PRICES[0], ""), float), number(values.get(PRICES[1], ""), float))
