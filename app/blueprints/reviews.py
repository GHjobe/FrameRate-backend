"""Reviews and helpful votes. Owner: Dev 5 (DATA-03, DATA-05)."""
from flask import Blueprint, jsonify, request, session
from app.api_errors import api_error
from app.extensions import db
from app.models.rating import Rating
from app.models.review import Review, ReviewVote
from app.services.wilson import wilson_lower_bound
from app.utils.gates import contribution_block

bp = Blueprint("reviews", __name__, url_prefix="/api")


def review_to_dict(review, current_user_id=None):
    helpful_count = 0
    not_helpful_count = 0
    user_vote = None

    for v in review.votes:
        if v.is_helpful:
            helpful_count += 1
        else:
            not_helpful_count += 1

        if current_user_id and v.user_id == current_user_id:
            user_vote = v.is_helpful

    total_votes = helpful_count + not_helpful_count
    wilson_score = round(wilson_lower_bound(helpful_count, total_votes), 4)

    return {
        "id": review.id,
        "rating_id": review.rating_id,
        "tmdb_id": review.rating.tmdb_id,
        "user_id": review.rating.user_id,
        "username": review.rating.user.username,
        "score": review.rating.score,
        "body": review.body,
        "contains_spoiler": review.contains_spoiler,
        "helpful_count": helpful_count,
        "not_helpful_count": not_helpful_count,
        "wilson_score": wilson_score,
        "user_vote": user_vote,
        "created_at": review.created_at.isoformat(),
        "updated_at": review.updated_at.isoformat(),
    }


def rating_only_to_dict(rating):
    return {
        "id": None,
        "rating_id": rating.id,
        "tmdb_id": rating.tmdb_id,
        "user_id": rating.user_id,
        "username": rating.user.username,
        "score": rating.score,
        "body": None,
        "contains_spoiler": False,
        "helpful_count": 0,
        "not_helpful_count": 0,
        "wilson_score": 0.0,
        "user_vote": None,
        "created_at": rating.created_at.isoformat(),
        "updated_at": rating.updated_at.isoformat(),
    }


@bp.route("/movies/<int:tmdb_id>/reviews", methods=["GET"])
def get_movie_reviews(tmdb_id):
    sort = request.args.get("sort", "helpful")
    if sort not in ("helpful", "newest"):
        return api_error("VALIDATION_ERROR", "Invalid sort option.", 400, fields={"sort": "Use 'helpful' or 'newest'"})

    current_user_id = session.get("user_id")

    ratings = (
        Rating.query.filter_by(tmdb_id=tmdb_id, status="active")
        .order_by(Rating.created_at.desc())
        .all()
    )

    text_reviews = []
    rating_only = []

    for rating in ratings:
        if rating.review:
            if not rating.review.is_hidden:
                text_reviews.append(review_to_dict(rating.review, current_user_id))
        else:
            rating_only.append(rating_only_to_dict(rating))

    if sort == "helpful":
        text_reviews.sort(key=lambda item: (item["wilson_score"], item["created_at"]), reverse=True)
    else:
        text_reviews.sort(key=lambda item: item["created_at"], reverse=True)

    return jsonify(text_reviews + rating_only), 200


@bp.route("/movies/<int:tmdb_id>/reviews", methods=["POST"])
def create_review(tmdb_id):
    user_id = session.get("user_id")
    if not user_id:
        return api_error("UNAUTHORIZED", "Please log in first.", 401)
    blocked = contribution_block(user_id)  # SEC-06: verified, not suspended
    if blocked:
        return blocked

    rating = Rating.query.filter_by(user_id=user_id, tmdb_id=tmdb_id).first()
    if not rating:
        return api_error("RATING_REQUIRED", "Rate the movie first before writing a review.", 400)

    if rating.review:
        return api_error("CONFLICT", "You already have a review for this movie.", 409)

    data = request.get_json() or {}
    body = data.get("body", "").strip()
    contains_spoiler = bool(data.get("contains_spoiler", False))

    if not body:
        return api_error("VALIDATION_ERROR", "Review cannot be empty.", 400, fields={"body": "Required"})

    new_review = Review(
        rating_id=rating.id,
        body=body,
        contains_spoiler=contains_spoiler,
    )
    db.session.add(new_review)
    db.session.commit()

    return jsonify(review_to_dict(new_review, user_id)), 201


@bp.route("/reviews/<int:review_id>", methods=["PUT", "PATCH"])
def update_review(review_id):
    user_id = session.get("user_id")
    if not user_id:
        return api_error("UNAUTHORIZED", "Please log in first.", 401)
    blocked = contribution_block(user_id)  # SEC-06: verified, not suspended
    if blocked:
        return blocked

    review = db.session.get(Review, review_id)
    if not review:
        return api_error("NOT_FOUND", "Review not found.", 404)

    if review.rating.user_id != user_id:
        return api_error("FORBIDDEN", "You can only edit your own review.", 403)

    data = request.get_json() or {}

    if "body" in data:
        body = data.get("body", "").strip()
        if not body:
            return api_error("VALIDATION_ERROR", "Review cannot be empty.", 400, fields={"body": "Cannot be blank"})
        review.body = body

    if "contains_spoiler" in data:
        review.contains_spoiler = bool(data.get("contains_spoiler"))

    db.session.commit()
    return jsonify(review_to_dict(review, user_id)), 200


@bp.route("/reviews/<int:review_id>", methods=["DELETE"])
def delete_review(review_id):
    user_id = session.get("user_id")
    if not user_id:
        return api_error("UNAUTHORIZED", "Please log in first.", 401)

    review = db.session.get(Review, review_id)
    if not review:
        return api_error("NOT_FOUND", "Review not found.", 404)

    if review.rating.user_id != user_id:
        return api_error("FORBIDDEN", "You can only delete your own review.", 403)

    db.session.delete(review)
    db.session.commit()
    return jsonify({"message": "Review deleted."}), 200


@bp.route("/reviews/<int:review_id>/vote", methods=["POST"])
def vote_review(review_id):
    user_id = session.get("user_id")
    if not user_id:
        return api_error("UNAUTHORIZED", "Please log in first.", 401)

    review = db.session.get(Review, review_id)
    if not review or review.is_hidden:
        return api_error("NOT_FOUND", "Review not found.", 404)

    if review.rating.user_id == user_id:
        return api_error("FORBIDDEN", "You cannot vote on your own review.", 403)

    data = request.get_json() or {}
    is_helpful = data.get("is_helpful")
    if not isinstance(is_helpful, bool):
        return api_error("VALIDATION_ERROR", "is_helpful must be true or false.", 400, fields={"is_helpful": "Must be a boolean"})

    vote = ReviewVote.query.filter_by(user_id=user_id, review_id=review_id).first()
    if vote:
        vote.is_helpful = is_helpful
        status_code = 200
    else:
        vote = ReviewVote(user_id=user_id, review_id=review_id, is_helpful=is_helpful)
        db.session.add(vote)
        status_code = 201

    db.session.commit()
    return jsonify(review_to_dict(review, user_id)), status_code


@bp.route("/reviews/<int:review_id>/vote", methods=["DELETE"])
def delete_review_vote(review_id):
    user_id = session.get("user_id")
    if not user_id:
        return api_error("UNAUTHORIZED", "Please log in first.", 401)

    vote = ReviewVote.query.filter_by(user_id=user_id, review_id=review_id).first()
    if not vote:
        return api_error("NOT_FOUND", "Vote not found.", 404)

    review = vote.review
    db.session.delete(vote)
    db.session.commit()
    return jsonify(review_to_dict(review, user_id)), 200