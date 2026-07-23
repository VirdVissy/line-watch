"""Rate limiter wired through slowapi.

We keep the default key (remote IP) intentionally simple — this is a demo
protecting the DB from runaway scripts, not a production abuse mitigation.
"""

from slowapi import Limiter
from slowapi.util import get_remote_address

limiter = Limiter(key_func=get_remote_address, default_limits=[])
