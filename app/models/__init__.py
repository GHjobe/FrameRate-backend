"""Every model must be imported here, otherwise `flask db migrate` will not see its table.
To add a table: create a file in this folder, import it below, then run
`flask db migrate -m "describe the change"` and `flask db upgrade`."""

from .favorite import Favorite
from .movie import Movie
from .preferences import UserPreferences
from .rating import Rating
from .review import Review
from .user import User
from .watchlist import WatchlistItem
from .movie_stats import MovieStats
from .moderation import AuditLog, Report
from .review import ReviewVote
from .security import (
    AccountDevice,
    Device,
    DeviceException,
    EmailVerification,
    SignupIp,
    SuspicionCase,
    SuspicionCaseRating,
)

__all__ = [
    "AccountDevice", "AuditLog", "Device", "DeviceException", "EmailVerification", "Favorite", "Movie",
    "MovieStats", "Rating", "Report", "Review", "ReviewVote", "SignupIp", "SuspicionCase",
    "SuspicionCaseRating", "User", "UserPreferences", "WatchlistItem",
]