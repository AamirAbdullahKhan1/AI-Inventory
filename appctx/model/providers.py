"""Model providers: off, fake, replay and live (live lives in live.py and is imported only on demand).

Replaying can never reach the network: FakeProvider and ReplayProvider contain no network code and never import
live.py. A cache or script miss raises ModelMiss. It is never retried against a live provider.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path
import re
from threading import Lock
from time import monotonic

import jsonschema

MODES = ("live", "replay", "fake", "off")
CHARS_PER_TOKEN = 4


class ModelError(Exception):
    """A model call failed in a way the pipeline must report."""


class ModelMiss(ModelError):
    """Replay or fake mode had no stored answer. This is an error, never a reason to call a live model."""


class ModelOff(ModelError):
    pass


class BudgetExceeded(ModelError):
    pass


class NotAnalysed(ModelError):
    """The service refused or filtered a section. The section is reported as not analysed; the run continues."""


class Truncated(ModelError):
    """The reply hit the output limit; the caller should split the section and retry."""


IMAGE_TOKENS = 1100            # a high-detail picture, roughly, for budget checks before sending


@dataclass
class Request:
    pass_name: str
    artifact_id: str
    index: int
    system: str
    user: str
    schema: dict
    schema_name: str
    fake_context: dict = field(default_factory=dict)   # unit and entity tables, used only to resolve fake templates
    images: tuple = ()        # (mime type, base64 data) sent with the user message; the cache key uses the hash in `user`

    @property
    def estimated_tokens(self):
        return (len(self.system) + len(self.user)) // CHARS_PER_TOKEN + 1 + IMAGE_TOKENS * len(self.images)


@dataclass
class Result:
    data: dict
    usage: dict
    source: str          # live | cache | fake


def effort_variant():
    """A reasoning effort set in the environment for this run keys its answers apart. Unset, keys are unchanged."""
    import os
    return os.environ.get("AZURE_OPENAI_REASONING_EFFORT", "").strip()


PICTURE_PASSES = ("picture", "picture_vector")


def route(request, main, vision, variant):
    """(deployment, effort variant) for a request: picture requests go to the vision deployment when one is set. A separate
    vision deployment gets no reasoning-effort setting (models without reasoning reject it)."""
    if vision and vision != main and request.pass_name in PICTURE_PASSES:
        return vision, ""
    return main, variant


def cache_key(deployment, request, variant=""):
    parts = [deployment, request.system, request.user, request.schema] + ([f"reasoning_effort={variant}"] if variant else [])
    packed = json.dumps(parts, sort_keys=True, ensure_ascii=False)
    return sha256(packed.encode("utf-8")).hexdigest()


class Cache:
    """Responses under data/cache/, keyed by SHA-256(deployment, system prompt, user prompt, schema)."""
    def __init__(self, directory, store_prompts=False):
        self.directory = Path(directory)
        self.store_prompts = store_prompts
        self.lock = Lock()

    def path(self, key):
        return self.directory / f"{key}.json"

    def get(self, key):
        path = self.path(key)
        if not path.is_file():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def put(self, key, request, text, usage, deployment):
        entry = {"key": key, "deployment": deployment, "pass": request.pass_name, "artifact_id": request.artifact_id,
                 "index": request.index, "response": text, "usage": usage}
        if self.store_prompts:
            entry.update(system=request.system, user=request.user)
        with self.lock:
            self.directory.mkdir(parents=True, exist_ok=True)
            scratch = self.path(key).with_suffix(".tmp")
            scratch.write_text(json.dumps(entry, ensure_ascii=False), encoding="utf-8")
            scratch.replace(self.path(key))
            if request.pass_name not in PICTURE_PASSES:
                (self.directory / "_deployment.txt").write_text(deployment, encoding="utf-8")

    def delete_for(self, artifact_ids):
        removed = 0
        for path in self.directory.glob("*.json"):
            try:
                entry = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if entry.get("artifact_id") in artifact_ids:
                path.unlink()
                removed += 1
        return removed


class Budget:
    """Per-run caps on calls, estimated input tokens and reported output tokens, plus what is left of the session cap.
    A cap stops the run as partial; nothing is sent after it is reached."""
    def __init__(self, max_calls=400, max_input_tokens=3_000_000, max_output_tokens=400_000, session_input_remaining=None):
        self.max_calls, self.max_input_tokens, self.max_output_tokens = max_calls, max_input_tokens, max_output_tokens
        self.session_input_remaining = session_input_remaining
        self.calls = self.input_tokens = self.output_tokens = 0
        self.lock = Lock()

    def charge(self, request):
        with self.lock:
            if self.calls + 1 > self.max_calls:
                raise BudgetExceeded(f"the run reached its limit of {self.max_calls} model calls")
            if self.input_tokens + request.estimated_tokens > self.max_input_tokens:
                raise BudgetExceeded(f"the run reached its limit of {self.max_input_tokens:,} input tokens")
            if self.output_tokens >= self.max_output_tokens:
                raise BudgetExceeded(f"the run reached its limit of {self.max_output_tokens:,} output tokens")
            if self.session_input_remaining is not None and self.input_tokens + request.estimated_tokens > self.session_input_remaining:
                raise BudgetExceeded("the session limit of live input tokens was reached; live work stops until the user raises it")
            self.calls += 1
            self.input_tokens += request.estimated_tokens

    def record(self, usage):
        with self.lock:
            self.output_tokens += usage.get("completion_tokens", 0)


class Usage:
    def __init__(self):
        self.lock = Lock()
        self.values = {"calls": 0, "live_calls": 0, "cached_calls": 0, "fake_calls": 0, "prompt_tokens": 0,
                       "completion_tokens": 0, "cached_tokens": 0}
        self.by_artifact = {}

    def add(self, result, artifact_id=None, seconds=0.0):
        with self.lock:
            # per document: the tokens each answer cost when it was made (a cached answer keeps its original usage),
            # so a replay reports the same efficiency as the live run that produced the answers
            row = self.by_artifact.setdefault(artifact_id or "", {"calls": 0, "input_tokens": 0, "output_tokens": 0,
                                                                 "cached_input_tokens": 0, "reasoning_tokens": 0,
                                                                 "model_seconds": 0.0})
            row["calls"] += 1
            row["input_tokens"] += result.usage.get("prompt_tokens", 0)
            row["output_tokens"] += result.usage.get("completion_tokens", 0)
            row["cached_input_tokens"] += result.usage.get("cached_tokens", 0)
            row["reasoning_tokens"] += result.usage.get("reasoning_tokens", 0)
            row["model_seconds"] += seconds
            self.values["calls"] += 1
            kind = {"live": "live_calls", "cache": "cached_calls", "fake": "fake_calls"}[result.source]
            self.values[kind] += 1
            if result.source != "cache":
                self.values["prompt_tokens"] += result.usage.get("prompt_tokens", 0)
                self.values["completion_tokens"] += result.usage.get("completion_tokens", 0)
                self.values["cached_tokens"] += result.usage.get("cached_tokens", 0)

    def snapshot(self):
        with self.lock:
            return dict(self.values)


def check_schema(data, schema):
    try:
        jsonschema.validate(data, schema)
    except jsonschema.ValidationError as error:
        raise ModelError(f"reply does not match the required schema: {error.message[:160]}") from error


class OffProvider:
    mode = "off"

    def complete(self, request):
        raise ModelOff("model mode is off")


class FakeProvider:
    """Scripted replies from fixtures/fake_replies.json, keyed by (artifact_id, pass, section_index)."""
    mode = "fake"

    def __init__(self, path):
        self.script = json.loads(Path(path).read_text(encoding="utf-8"))

    def complete(self, request):
        try:
            reply = self.script[request.artifact_id][request.pass_name][str(request.index)]
        except KeyError as error:
            raise ModelMiss(f"no scripted reply for ({request.artifact_id}, {request.pass_name}, {request.index})") from error
        if isinstance(reply, dict) and "_refusal" in reply:          # scripted refusal / content filter for testing
            raise NotAnalysed(reply["_refusal"])
        if isinstance(reply, dict) and "_truncated" in reply:
            raise Truncated("scripted truncation")
        data = resolve_templates(reply, request.fake_context)
        check_schema(data, request.schema)
        return Result(data, {"prompt_tokens": request.estimated_tokens, "completion_tokens": len(json.dumps(data)) // CHARS_PER_TOKEN,
                             "cached_tokens": 0}, "fake")


class NotShown(ModelMiss):
    """A scripted reply names a unit the request did not include. The entry is dropped; an ambiguous match stays an error."""


def resolve_templates(value, context):
    """Fill {{u:text}} with the unit number whose text contains it and {{e:type:Name}} with an entity reference.

    This lets scripted replies survive prompt and ordering changes. An unresolved or ambiguous template is a
    ModelMiss, so the script can never silently point at the wrong unit.
    """
    if isinstance(value, dict):
        return {key: resolve_templates(item, context) for key, item in value.items()}
    if isinstance(value, list):
        out = []
        for item in value:
            try:
                out.append(resolve_templates(item, context))
            except NotShown:
                continue              # the scripted entry cites a unit this request did not show (read by rules instead)
        return out
    if not isinstance(value, str) or "{{" not in value:
        return value

    def fill(match):
        kind, _, rest = match[1].partition(":")
        if kind == "u":
            found = [number for number, text in context.get("units", {}).items() if rest in " ".join(text.split())]
            if not found:
                raise NotShown(f"template {{{{u:{rest[:40]}...}}}} cites a unit not shown")
            if len(found) != 1:
                raise ModelMiss(f"template {{{{u:{rest[:40]}...}}}} matched {len(found)} units")
            return found[0]
        if kind == "ue":
            text, _, nth = rest.partition("#")
            found = [number for number, unit in context.get("units", {}).items() if " ".join(unit.split()) == text]
            position = int(nth) - 1 if nth else 0
            if not found:
                raise NotShown(f"template {{{{ue:{rest[:40]}}}}} cites a unit not shown")
            if (not nth and len(found) != 1) or position >= len(found):
                raise ModelMiss(f"template {{{{ue:{rest[:40]}}}}} matched {len(found)} units")
            return found[position]
        if kind == "e":
            entity_type, _, name = rest.partition(":")
            found = [ref for ref, label in context.get("entities", {}).items() if label == f"{entity_type}:{name}"]
            if len(found) != 1:
                raise ModelMiss(f"template {{{{e:{rest}}}}} matched {len(found)} entities")
            return found[0]
        if kind == "r":
            found = [ref for ref, text in context.get("requirements", {}).items() if rest in " ".join(text.split())]
            if len(found) != 1:
                raise ModelMiss(f"template {{{{r:{rest}}}}} matched {len(found)} requirements")
            return found[0]
        raise ModelMiss(f"unknown template kind '{kind}'")
    return re.sub(r"\{\{(.+?)\}\}", fill, value)


class ReplayProvider:
    """Answers only from the cache. A miss is an error and is never sent anywhere."""
    mode = "replay"

    def __init__(self, cache, deployment):
        import os
        self.cache, self.deployment = cache, deployment
        vision = os.environ.get("AZURE_OPENAI_VISION_DEPLOYMENT", "")
        self.vision = "" if vision == "main" else vision

    def complete(self, request):
        deployment, variant = route(request, self.deployment, self.vision, effort_variant())
        entry = self.cache.get(cache_key(deployment, request, variant))
        if entry is None:
            raise ModelMiss(f"replay mode has no cached answer for ({request.artifact_id}, {request.pass_name}, "
                            f"{request.index}); nothing was sent")
        data = json.loads(entry["response"])
        check_schema(data, request.schema)
        return Result(data, entry.get("usage", {}), "cache")


def make_provider(mode, *, data_dir, root, fixtures=None, consent=False, store_prompts=False, env_file=None):
    """The single place a provider is chosen. Only the 'live' branch imports network code."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    cache = Cache(Path(data_dir) / "cache", store_prompts=store_prompts)
    if mode == "off":
        return OffProvider()
    if mode == "fake":
        return FakeProvider(Path(fixtures or Path(root) / "fixtures") / "fake_replies.json")
    if mode == "replay":
        from .config import deployment_name
        return ReplayProvider(cache, deployment_name(root, data_dir))
    if not consent:
        raise ModelError("Live mode needs explicit consent: pass --live-consent (CLI) or tick the consent box (UI).")
    from .config import load_config
    from .live import LiveProvider   # the only import of network code
    config = load_config(root, env_file)
    if not config.complete:
        raise ModelError("Live mode needs AZURE_OPENAI_ENDPOINT, AZURE_OPENAI_DEPLOYMENT and AZURE_OPENAI_API_KEY "
                         "in the environment or a git-ignored azure.env.")
    return LiveProvider(config, cache)


class Gateway:
    """Runs requests with a concurrency limit, a budget and a deadline. Failures are returned, not hidden."""
    def __init__(self, provider, budget=None, concurrency=4, deadline_seconds=1800):
        self.provider, self.budget, self.usage = provider, budget or Budget(), Usage()
        self.concurrency = concurrency
        self.deadline = monotonic() + deadline_seconds
        self.stop_reason = None
        self.misses = []              # replay requests with no recorded answer (never sent; their regions are listed)
        if hasattr(provider, "before_send"):
            provider.before_send = self.budget.charge   # charged only when a request really leaves, never on cache hits

    def tolerated_miss(self, outcome):
        """A replay with no recorded answer for a request (because the request changed) is recorded and its region is left
        unanalysed, so a replay of older answers still finishes. A fake miss stays an error: scripts must be complete."""
        if isinstance(outcome, ModelMiss) and getattr(self.provider, "mode", None) == "replay":
            self.misses.append(str(outcome)[:160])
            return True
        return False

    def one(self, request):
        if monotonic() > self.deadline:
            raise BudgetExceeded("the run deadline passed")
        started = monotonic()
        result = self.provider.complete(request)
        if result.source == "live":
            self.budget.record(result.usage)
        self.usage.add(result, request.artifact_id, monotonic() - started)
        return result

    def run_many(self, requests):
        """Returns a list of (request, Result | exception) in request order."""
        out = [None] * len(requests)

        def work(position):
            try:
                out[position] = (requests[position], self.one(requests[position]))
            except ModelError as error:
                if isinstance(error, BudgetExceeded):
                    self.stop_reason = str(error)
                out[position] = (requests[position], error)
        with ThreadPoolExecutor(self.concurrency, thread_name_prefix="model") as pool:
            list(pool.map(work, range(len(requests))))
        return out
