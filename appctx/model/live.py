"""Azure OpenAI chat completions with strict JSON-schema output. Imported only for an explicitly consented live run."""
import json
from time import monotonic, sleep
from urllib import error, parse, request as urlrequest

from .providers import ModelError, Result, Truncated, cache_key

RETRYABLE = {408, 429, 500, 502, 503, 504}
CALL_TIMEOUT = 120
TOTAL_DEADLINE = 300


class NoRedirect(urlrequest.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class LiveProvider:
    mode = "live"

    def __init__(self, config, cache):
        url = parse.urlsplit(config.endpoint)
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ModelError("AZURE_OPENAI_ENDPOINT must be an https resource URL without credentials or query.")
        self.config, self.cache = config, cache
        self.before_send = lambda request: None
        self.opener = urlrequest.build_opener(NoRedirect())

    def body(self, request):
        body = {"messages": [{"role": "system", "content": request.system}, {"role": "user", "content": request.user}],
                "response_format": {"type": "json_schema", "json_schema": {"name": request.schema_name, "strict": True,
                                                                           "schema": request.schema}},
                "max_completion_tokens": 8000}
        if self.config.reasoning_effort:      # Some deployments reject this parameter, so it is opt-in.
            body["reasoning_effort"] = self.config.reasoning_effort
        return body

    def complete(self, request):
        key = cache_key(self.config.deployment, request)
        hit = self.cache.get(key)
        if hit is not None:
            return Result(json.loads(hit["response"]), hit.get("usage", {}), "cache")
        self.before_send(request)
        text, usage = self.send(request)
        self.cache.put(key, request, text, usage, self.config.deployment)
        return Result(json.loads(text), usage, "live")

    def send(self, request):
        url = (f"{self.config.endpoint}/openai/deployments/{parse.quote(self.config.deployment)}/chat/completions"
               f"?api-version={parse.quote(self.config.api_version)}")
        payload = json.dumps(self.body(request)).encode("utf-8")
        started = monotonic()
        for attempt in range(4):
            req = urlrequest.Request(url, data=payload, method="POST",
                                     headers={"Content-Type": "application/json", "api-key": self.config.api_key})
            try:
                with self.opener.open(req, timeout=CALL_TIMEOUT) as response:
                    reply = json.loads(response.read().decode("utf-8"))
                return self.read_reply(reply)
            except error.HTTPError as problem:
                status, wait = problem.code, problem.headers.get("Retry-After")
                if status in RETRYABLE and attempt < 3:
                    pause = min(60, float(wait) if wait and wait.replace(".", "", 1).isdigit() else 2 ** attempt)
                    if monotonic() - started + pause > TOTAL_DEADLINE:
                        raise ModelError(f"model request kept failing (HTTP {status}) within the deadline") from None
                    sleep(pause)
                    continue
                raise ModelError(f"model request failed (HTTP {status})") from None
            except (TimeoutError, OSError) as problem:
                if attempt < 3 and monotonic() - started + 2 ** attempt < TOTAL_DEADLINE:
                    sleep(2 ** attempt)
                    continue
                raise ModelError(self.config.redact(f"model request failed: {type(problem).__name__}")) from None
        raise ModelError("model request failed")

    @staticmethod
    def read_reply(reply):
        try:
            choice = reply["choices"][0]
            text = choice["message"]["content"]
        except (KeyError, IndexError, TypeError) as problem:
            raise ModelError("model reply had an unexpected shape") from problem
        if choice.get("finish_reason") == "length":
            raise Truncated("the model output was truncated")
        if not text:
            raise ModelError("model reply was empty")
        usage = reply.get("usage") or {}
        details = usage.get("prompt_tokens_details") or {}
        return text, {"prompt_tokens": usage.get("prompt_tokens", 0), "completion_tokens": usage.get("completion_tokens", 0),
                      "cached_tokens": details.get("cached_tokens", 0)}
