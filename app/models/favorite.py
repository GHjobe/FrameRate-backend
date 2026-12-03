from ..extensions import db
from .base import utcnow


class Favorite(db.Model):
    """A movie a user marked as a favorite. It shows on their profile."""

    __tablename__ = "favorites"

    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    tmdb_id = db.Column(db.Integer, db.ForeignKey("movies.tmdb_id", ondelete="RESTRICT"), primary_key=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)

    movie = db.relationship("Movie")