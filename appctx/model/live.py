"""Azure OpenAI chat completions with strict JSON-schema output. Imported only for an explicitly consented live run."""
import json
from time import monotonic, sleep
from urllib import error, parse, request as urlrequest

from .providers import ModelError, NotAnalysed, Result, Truncated, cache_key, check_schema, effort_variant, route

RETRYABLE = {408, 429, 500, 502, 503, 504}
TOTAL_DEADLINE = 900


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
        user = request.user
        if request.images:            # a vision request: the text, then each picture as a data URL
            user = [{"type": "text", "text": request.user}] + [
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}", "detail": "high"}} for mime, data in request.images]
        body = {"messages": [{"role": "system", "content": request.system}, {"role": "user", "content": user}],
                "response_format": {"type": "json_schema", "json_schema": {"name": request.schema_name, "strict": True,
                                                                           "schema": request.schema}},
                "max_completion_tokens": self.config.max_output_tokens}
        deployment, _ = route(request, self.config.deployment, self.config.vision_deployment, "")
        if self.config.reasoning_effort and deployment == self.config.deployment:   # opt-in; never sent to the vision deployment
            body["reasoning_effort"] = self.config.reasoning_effort
        return body

    def complete(self, request):
        deployment, variant = route(request, self.config.deployment, self.config.vision_deployment, effort_variant())
        key = cache_key(deployment, request, variant)
        hit = self.cache.get(key)
        if hit is not None:
            return Result(json.loads(hit["response"]), hit.get("usage", {}), "cache")
        self.before_send(request)
        text, usage = self.send(request)
        try:
            data = json.loads(text)
        except ValueError:
            raise ModelError("the model reply was not valid JSON") from None
        check_schema(data, request.schema)
        self.cache.put(key, request, text, usage, deployment)
        return Result(data, usage, "live")

    def send(self, request):
        deployment, _ = route(request, self.config.deployment, self.config.vision_deployment, "")
        url = (f"{self.config.endpoint}/openai/deployments/{parse.quote(deployment)}/chat/completions"
               f"?api-version={parse.quote(self.config.api_version)}")
        payload = json.dumps(self.body(request)).encode("utf-8")
        started = monotonic()
        for attempt in range(4):
            req = urlrequest.Request(url, data=payload, method="POST",
                                     headers={"Content-Type": "application/json", "api-key": self.config.api_key})
            try:
                with self.opener.open(req, timeout=self.config.timeout) as response:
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
                raise ModelError(self.explain(status, problem)) from None
            except (TimeoutError, OSError) as problem:
                if attempt < 3 and monotonic() - started + 2 ** attempt < TOTAL_DEADLINE:
                    sleep(2 ** attempt)
                    continue
                raise ModelError(self.config.redact(f"model request failed: {type(problem).__name__}")) from None
        raise ModelError("model request failed")

    def explain(self, status, problem):
        """One line that names the setting to change. Never includes the key or the request."""
        try:
            detail = json.loads(self.config.redact(problem.read().decode("utf-8", "replace"))).get("error", {})
            text = f"{detail.get('param') or ''} {detail.get('code') or ''} {detail.get('message') or ''}".lower()
        except (ValueError, AttributeError, OSError):
            text = ""
        if status == 400:
            if "reasoning_effort" in text:
                return "the deployment rejected 'reasoning_effort': remove AZURE_OPENAI_REASONING_EFFORT"
            if "max_completion_tokens" in text:
                return ("the API version rejected 'max_completion_tokens': set AZURE_OPENAI_API_VERSION to 2024-10-21 or later")
            if "response_format" in text or "json_schema" in text or "strict" in text:
                return "the deployment or API version does not support strict JSON schema output: use AZURE_OPENAI_API_VERSION 2024-10-21 or later and a model that supports structured outputs"
            if "image" in text and ("support" in text or "invalid" in text or "vision" in text):
                return "the deployment does not accept pictures: set a vision-capable deployment to read pictures"
            if "content_filter" in text or "responsibleai" in text:
                return "the service content filter blocked the request (HTTP 400)"
            return self.config.redact(f"model request rejected (HTTP 400): {text.strip()[:160] or 'no detail'}")
        if status in (401, 403):
            return f"the service refused the credentials (HTTP {status}): check AZURE_OPENAI_API_KEY and the resource access"
        if status == 404:
            return "deployment or endpoint not found (HTTP 404): check AZURE_OPENAI_DEPLOYMENT, AZURE_OPENAI_ENDPOINT and AZURE_OPENAI_API_VERSION"
        return f"model request failed (HTTP {status})"

    @staticmethod
    def read_reply(reply):
        try:
            choice = reply["choices"][0]
            text = choice["message"].get("content")
        except (KeyError, IndexError, TypeError) as problem:
            raise ModelError("model reply had an unexpected shape") from problem
        message = choice.get("message") or {}
        if choice.get("finish_reason") == "content_filter":
            raise NotAnalysed("the service content filter stopped this section (finish_reason content_filter)")
        if message.get("refusal"):
            raise NotAnalysed("the model refused this section: " + str(message["refusal"])[:160])
        if choice.get("finish_reason") == "length":
            raise Truncated("the model output was truncated (reasoning tokens also count against AZURE_OPENAI_MAX_OUTPUT_TOKENS)")
        if not text:
            raise ModelError("model reply was empty")
        usage = reply.get("usage") or {}
        details = usage.get("prompt_tokens_details") or {}
        return text, {"prompt_tokens": usage.get("prompt_tokens", 0), "completion_tokens": usage.get("completion_tokens", 0),
                      "cached_tokens": details.get("cached_tokens", 0),
                      "reasoning_tokens": (usage.get("completion_tokens_details") or {}).get("reasoning_tokens", 0)}
