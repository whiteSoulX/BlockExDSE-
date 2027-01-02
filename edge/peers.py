"""B-06b: where the other edge validators are.

Normally all four run on one computer (ports 9001 to 9004). VALIDATOR_URLS moves some of them to other computers:

    VALIDATOR_URLS="2=http://192.168.43.12:9002,3=http://192.168.43.13:9003"

Validator 1 is the gateway itself and cannot be moved."""
from urllib.parse import urlparse


def parse(text: str) -> dict:
    """"2=http://host:9002,3=..." -> {2: "http://host:9002", 3: ...}. Raises ValueError for anything else."""
    out = {}
    for item in [x.strip() for x in (text or "").split(",") if x.strip()]:
        number, sep, url = item.partition("=")
        url = url.strip().rstrip("/")
        if not sep or number.strip() not in ("2", "3", "4") or urlparse(url).scheme not in ("http", "https"):
            raise ValueError(f"VALIDATOR_URLS: '{item}' is not like 2=http://192.168.0.12:9002 (validators 2, 3 and 4 only)")
        out[int(number)] = url
    return out
