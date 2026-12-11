from contextvars import ContextVar

# The request being handled, so a signal (which has no request) can still say who did it
_current_request = ContextVar("audit_request", default=None)


def set_request(request):
    return _current_request.set(request)


def reset_request(token):
    _current_request.reset(token)


def get_request():
    return _current_request.get()


def client_ip(request):
    """
    The address the request came from. Only REMOTE_ADDR is used: headers such as
    X-Forwarded-For can be written by the visitor, so they cannot be trusted in a log.
    """
    if request is None:
        return None

    return request.META.get("REMOTE_ADDR") or None
