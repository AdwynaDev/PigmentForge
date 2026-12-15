import hashlib
import logging
import re
from http.client import HTTPException
from urllib.error import URLError
from urllib.request import (
    HTTPRedirectHandler,
    Request,
    build_opener,
)

from django.core.cache import cache


logger = logging.getLogger(__name__)

API_URL = "https://api.pwnedpasswords.com/range/"
API_TIMEOUT = 3
CACHE_TIMEOUT = 86400
MAX_RESPONSE_SIZE = 200_000


class PasswordSecurityUnavailable(Exception):
    pass


class NoRedirectHandler(HTTPRedirectHandler):
    def redirect_request(
        self,
        req,
        fp,
        code,
        msg,
        headers,
        newurl,
    ):
        return None


def urlopen(request, timeout):
    opener = build_opener(NoRedirectHandler())

    return opener.open(request, timeout=timeout)


def fetch_password_range(prefix):
    if not re.fullmatch(r"[A-F0-9]{5}", prefix):
        raise ValueError("Invalid password hash prefix.")

    cache_key = f"pigmentforge:pwned-passwords:v1:{prefix}"
    cached_result = cache.get(cache_key)

    if cached_result is not None:
        return cached_result

    request = Request(
        f"{API_URL}{prefix}",
        headers={
            "User-Agent": "PigmentForge",
            "Add-Padding": "true",
        },
    )

    try:
        with urlopen(request, timeout=API_TIMEOUT) as response:
            if response.status != 200:
                raise PasswordSecurityUnavailable(
                    "Password security service unavailable."
                )

            raw_data = response.read(MAX_RESPONSE_SIZE + 1)

            content_length = response.headers.get("Content-Length")

            if content_length is not None:
                if (
                    not content_length.isascii()
                    or not content_length.isdecimal()
                    or int(content_length) != len(raw_data)
                ):
                    raise PasswordSecurityUnavailable(
                        "Incomplete password security response."
                    )

        if len(raw_data) > MAX_RESPONSE_SIZE:
            raise PasswordSecurityUnavailable(
                "Invalid password security response."
            )

        response_data = raw_data.decode("ascii")

        results = {}

        for line in response_data.splitlines():
            suffix, separator, count = line.partition(":")

            if (
                separator != ":"
                or not re.fullmatch(r"[A-F0-9]{35}", suffix)
                or not re.fullmatch(r"[0-9]{1,12}", count)
                or suffix in results
            ):
                raise PasswordSecurityUnavailable(
                    "Invalid password security response."
                )

            results[suffix] = int(count)

        if not results:
            raise PasswordSecurityUnavailable(
                "Empty password security response."
            )

    except (
        URLError,
        OSError,
        UnicodeError,
        HTTPException,
        PasswordSecurityUnavailable,
    ):
        logger.warning(
            "Password security verification unavailable."
        )

        raise PasswordSecurityUnavailable(
            "Password security service unavailable."
        ) from None

    cache.set(cache_key, results, timeout=CACHE_TIMEOUT)

    return results


def is_password_compromised(password):
    password_hash = hashlib.sha1(
        password.encode("utf-8"),
        usedforsecurity=False,
    ).hexdigest().upper()

    prefix = password_hash[:5]
    suffix = password_hash[5:]

    results = fetch_password_range(prefix)

    return results.get(suffix, 0) > 0
