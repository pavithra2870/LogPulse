"""Server addresses never go to the hosted model: they leave as srv-1, srv-2 ... and come back as the real ones."""
import re
import threading

IP = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?!\d|\.\d)")
ALIAS = re.compile(r"\bsrv[-_ ]?(\d+)\b", re.I)
_number, _address, _lock = {}, {}, threading.Lock()


def _alias(ip):
    with _lock:
        if ip not in _number:
            _number[ip] = len(_number) + 1
            _address[_number[ip]] = ip
        return f"srv-{_number[ip]}"


def hide(value):
    """Replace every IP address in a string, list or dict."""
    if isinstance(value, str):
        return IP.sub(lambda m: _alias(m.group()), value)
    if isinstance(value, list):
        return [hide(v) for v in value]
    if isinstance(value, dict):
        return {k: hide(v) for k, v in value.items()}
    return value


def show(value):
    """Put the real addresses back. An alias we never gave out stays as it is, so the checker can reject it."""
    if isinstance(value, str):
        return ALIAS.sub(lambda m: _address.get(int(m.group(1)), m.group()), value)
    if isinstance(value, list):
        return [show(v) for v in value]
    if isinstance(value, dict):
        return {k: show(v) for k, v in value.items()}
    return value
