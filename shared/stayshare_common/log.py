import logging
import sys

from .config import get_settings


class _TraceFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        from .tracing import current_trace_id

        record.trace_id = current_trace_id() or "-"
        return True


def setup_logging(service_name: str | None = None) -> logging.Logger:
    """One log line per event: time level service trace=<id> message."""
    s = get_settings()
    name = service_name or s.service_name
    root = logging.getLogger()
    if not getattr(root, "_stayshare_configured", False):
        handler = logging.StreamHandler(sys.stdout)
        handler.addFilter(_TraceFilter())
        handler.setFormatter(logging.Formatter(
            f"%(asctime)s %(levelname)s {name} trace=%(trace_id)s %(name)s: %(message)s"))
        root.handlers = [handler]
        root.setLevel(s.log_level)
        logging.getLogger("aiokafka").setLevel(logging.WARNING)
        root._stayshare_configured = True  # type: ignore[attr-defined]
    return logging.getLogger(name)
