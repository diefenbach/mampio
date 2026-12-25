"""Rate limits for the REST API, which the MCP server applies too (`mampio.mcp_server.user_from_authorization`).

The rates are in `REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"]`. DRF counts requests in Django's default cache, a
LocMemCache in each process: the API (one gunicorn worker) and the MCP server count separately, and a restart
resets the counts.

This module must not import DRF views: APIView loads these classes from the settings when it is imported.
"""

from rest_framework.throttling import UserRateThrottle


class BurstRateThrottle(UserRateThrottle):
    """Limit short bursts: the "burst" rate per user, or per client IP for anonymous requests."""

    scope = "burst"


class SustainedRateThrottle(UserRateThrottle):
    """Limit sustained use: the "sustained" rate per user, or per client IP for anonymous requests."""

    scope = "sustained"

