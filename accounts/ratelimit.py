"""Small cache-backed rate limiter for sensitive endpoints."""
import functools
import time

from django.core.cache import cache
from django.http import HttpResponse, JsonResponse


def client_ip(request):
    fwd = request.META.get("HTTP_X_FORWARDED_FOR")
    return (fwd.split(",")[0].strip() if fwd else request.META.get("REMOTE_ADDR", "")) or "unknown"


def hit(bucket: str, ident: str, limit: int, window: int) -> bool:
    """Record a hit. Returns True when the caller is still within the limit."""
    key = f"rl:{bucket}:{ident}"
    now = time.time()
    stamps = [t for t in cache.get(key, []) if now - t < window]
    if len(stamps) >= limit:
        cache.set(key, stamps, window)
        return False
    stamps.append(now)
    cache.set(key, stamps, window)
    return True


def ratelimit(bucket, limit=10, window=60, methods=("POST",), per_user=False):
    def deco(view):
        @functools.wraps(view)
        def wrapper(request, *a, **kw):
            if request.method in methods:
                ident = str(request.user.pk) if per_user and request.user.is_authenticated else client_ip(request)
                if not hit(bucket, ident, limit, window):
                    msg = "Too many attempts. Wait a minute, then try again."
                    if request.headers.get("x-requested-with") == "fetch" or request.path.startswith("/api/"):
                        return JsonResponse({"error": msg}, status=429)
                    return HttpResponse(msg, status=429)
            return view(request, *a, **kw)
        return wrapper
    return deco
