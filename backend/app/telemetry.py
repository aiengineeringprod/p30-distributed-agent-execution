"""Trace spans for ingress, queue operations, step execution, recovery and persistence.

Spans go to the OpenTelemetry API. Without an OTLP endpoint they are no-ops, so tests and local
runs stay quiet. Attributes carry identifiers and states only, never payload content.
"""

import os
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace

TRACER = trace.get_tracer("p30.distributed-agent-execution")


@contextmanager
def traced(name: str, **attributes: Any) -> Iterator[trace.Span]:
    with TRACER.start_as_current_span(name) as span:
        for key, value in attributes.items():
            if value is not None:
                span.set_attribute(key, value if isinstance(value, (str, int, float, bool)) else str(value))
        yield span


def configure_tracing() -> object | None:
    """Export spans over OTLP/HTTP when OTEL_EXPORTER_OTLP_ENDPOINT is set. Returns the provider."""
    if not os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT"):
        return None
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import BatchSpanProcessor

    provider = TracerProvider(resource=Resource.create({"service.name": "p30-distributed-agent-execution"}))
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(provider)
    return provider
