"""Langfuse implementation of the ``Tracer`` interface (D-016), on the official SDK (OpenTelemetry based).

``observe`` maps one-to-one onto ``start_as_current_observation``, so nesting follows the call stack:
the question span is the trace root, the retrieval and the model call are its children.
"""
from contextlib import ExitStack, contextmanager

from langfuse import get_client, propagate_attributes
from langfuse._client.constants import LANGFUSE_SDK_EXPERIMENT_ENVIRONMENT
from langfuse._client.propagation import _propagate_attributes  # internal; pinned to langfuse 5.3.0 (see link_to_dataset)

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
        self._link = None

    def link_to_dataset(self, dataset_id, project_id, item_ids, run_names):
        """Make every root observation whose metadata names a ``question_id`` and a ``method`` a dataset-item run.

        This writes the same ``langfuse.experiment.*`` attributes that the SDK's experiment runner writes (we cannot
        use that runner: it would run all questions of one method before the next, but the frozen protocol fixes the
        order question by question). ``run_names`` maps method -> experiment run name; the experiment id is derived
        exactly as the SDK and the server derive it, so repeated runs with one name group together. The attribute
        names are an internal contract of langfuse 5.3.0 and are checked remotely on the first trace of a run.
        """
        self._link = {"dataset_id": dataset_id, "items": set(item_ids),
                      "runs": {method: (name, self.client._create_experiment_id(
                          project_id=project_id, dataset_id=dataset_id, run_name=name)) for method, name in run_names.items()}}

    def experiment_id(self, method):
        return self._link["runs"][method][1]

    def _linked(self, metadata):
        """(run name, experiment id, dataset item id) for a root observation that belongs to a dataset item."""
        if not self._link or not metadata or "question_id" not in metadata or "method" not in metadata:
            return None
        if metadata["question_id"] not in self._link["items"]:
            raise ValueError(f"{metadata['question_id']} is not an item of the linked dataset")
        name, experiment_id = self._link["runs"][metadata["method"]]
        return name, experiment_id, metadata["question_id"]

    @contextmanager
    def observe(self, kind, name, input=None, metadata=None, model=None, tags=None):
        options = {"name": name, "as_type": kind, "input": input, "metadata": metadata}
        if kind == "generation":
            options["model"] = model
        with ExitStack() as stack:
            link = self._linked(metadata) if self._depth == 0 else None
            if self._depth == 0:  # trace root: trace name, tags and string metadata for filtering in the UI
                stack.enter_context(propagate_attributes(
                    trace_name=name, tags=list(tags or []),
                    metadata={k: str(v)[:200] for k, v in (metadata or {}).items()},
                    environment=LANGFUSE_SDK_EXPERIMENT_ENVIRONMENT if link else None))
            observation = stack.enter_context(self.client.start_as_current_observation(**options))
            if link:
                run_name, experiment_id, item_id = link
                stack.enter_context(_propagate_attributes(experiment={
                    "experiment_id": experiment_id, "experiment_name": run_name, "experiment_metadata": None,
                    "experiment_dataset_id": self._link["dataset_id"], "experiment_item_id": item_id,
                    "experiment_item_metadata": None, "experiment_item_root_observation_id": observation.id}))
            self._depth += 1
            try:
                yield _Handle(observation, self.client.get_current_trace_id())
            finally:
                self._depth -= 1

    def trace_url(self, trace_id):
        return self.client.get_trace_url(trace_id=trace_id)

    def flush(self):
        self.client.flush()
