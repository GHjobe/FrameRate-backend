from .auth import bp as auth_bp
from .genres import bp as genres_bp
from .health import bp as health_bp
from .mod_security import bp as mod_security_bp
from .moderation import bp as moderation_bp
from .movies import bp as movies_bp
from .preferences import bp as preferences_bp
from .ratings import bp as ratings_bp
from .recommendations import bp as recommendations_bp
from .reviews import bp as reviews_bp
from .users import bp as users_bp
from .watchlist import bp as watchlist_bp
from .watch_together import bp as watch_together_bp

def register_blueprints(app):
    for blueprint in (
        health_bp,
        auth_bp,
        movies_bp,
        genres_bp,
        ratings_bp,
        reviews_bp,
        watchlist_bp,
        preferences_bp,
        moderation_bp,
        mod_security_bp,
        recommendations_bp,
        users_bp,
        watch_together_bp
    ):
        app.register_blueprint(blueprint)