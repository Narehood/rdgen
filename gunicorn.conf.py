# Gunicorn configuration for rdgen
import os

# Host and port for Gunicorn to listen on
bind = "0.0.0.0:8000"

# Worker count for the private operator interface and streaming transfers.
workers = int(os.environ.get('WEB_CONCURRENCY', '2'))

# Threads per worker.
threads = 4

# Kill workers that are silent for more than this many seconds (default 30).
# Prevents a single hung runner request (e.g. slow GitHub API call or file
# upload) from tying up a worker indefinitely.
timeout = 120

# Graceful worker shutdown timeout
graceful_timeout = 30

# Restart workers after this many requests to clear memory leaks and stale
# DB connections over time.
max_requests = 1000
max_requests_jitter = 50

# Preload the application before forking workers, reducing memory usage
# and startup time per worker.
preload_app = True

# Activate your virtual environment if applicable
activate_base = True

# Path to your Django project's main WSGI application file
wsgi_app = "rdgen.wsgi.application"

# LOG_FORMAT=json: the gunicorn logs as one JSON object per line too
if os.environ.get("LOG_FORMAT", "").lower() == "json":
    logconfig_dict = {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {"json": {"()": "rdgen.jsonlog.JSONFormatter"}},
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "formatter": "json",
                "stream": "ext://sys.stdout",
            },
        },
        "loggers": {
            "gunicorn.error": {"handlers": ["console"], "level": "INFO", "propagate": False},
            # no access log, as with the text format (the healthcheck would fill it)
            "gunicorn.access": {"handlers": [], "propagate": False},
        },
    }
