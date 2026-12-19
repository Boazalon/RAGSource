"""Langfuse implementation of the ``Tracer`` interface (D-016), on the official SDK (OpenTelemetry based).

``observe`` maps one-to-one onto ``start_as_current_observation``, so nesting follows the call stack:
the question span is the trace root, the retrieval and the model call are its children.
"""
from contextlib import ExitStack, contextmanager

from langfuse import get_client, propagate_attributes

_UPDATE_FIELDS = {"input", "output", "metadata", "level", "status_message", "model"}


class _Handle:
    def __init__(self, observation, trace_id):
        self._observation, self.trace_id = observation, trace_id

    def update(self, **fields):
        mapped = {k: v for k, v in fields.items() if k in _UPDATE_FIELDS}
        if "usage" in fields:
            mapped["usage_details"] = fields["usage"]
        if "cost" in fields:
            mapped["cost_details"] = {**fields["cost"], "total": sum(fields["cost"].values())}
        self._observation.update(**mapped)

    def score(self, name, value, comment=None):
        self._observation.score_trace(name=name, value=float(value), comment=comment)


class LangfuseTracer:
    def __init__(self, client=None):
        self.client = client or get_client()  # reads LANGFUSE_PUBLIC_KEY, LANGFUSE_SECRET_KEY, LANGFUSE_HOST
        self._depth = 0

    @contextmanager
    def observe(self, kind, name, input=None, metadata=None, model=None, tags=None):
        options = {"name": name, "as_type": kind, "input": input, "metadata": metadata}
        if kind == "generation":
            options["model"] = model
        with ExitStack() as stack:
            if self._depth == 0:  # trace root: trace name, tags and string metadata for filtering in the UI
                stack.enter_context(propagate_attributes(
                    trace_name=name, tags=list(tags or []),
                    metadata={k: str(v)[:200] for k, v in (metadata or {}).items()}))
            observation = stack.enter_context(self.client.start_as_current_observation(**options))
            self._depth += 1
            try:
                yield _Handle(observation, self.client.get_current_trace_id())
            finally:
                self._depth -= 1

    def trace_url(self, trace_id):
        return self.client.get_trace_url(trace_id=trace_id)

    def flush(self):
        self.client.flush()
