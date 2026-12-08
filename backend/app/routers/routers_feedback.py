from fastapi import APIRouter, Depends, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from ..api.auth import get_current_user
from ..db import get_db
from ..dependencies import get_current_admin
from ..models.models_feedback import Feedback
from ..schemas.schemas_feedback import FeedbackCreate, FeedbackResponse, FeedbackSummary
from ..schemas.schemas_user import UserResponse

router = APIRouter(prefix="/feedback", tags=["feedback"])


@router.post("/", response_model=FeedbackResponse, status_code=201)
def create_feedback(
    payload: FeedbackCreate,
    db: Session = Depends(get_db),
    current_user: UserResponse = Depends(get_current_user),
):
    feedback = Feedback(user_id=current_user.id, rating=payload.rating, comment=payload.comment.strip())
    db.add(feedback)
    db.commit()
    db.refresh(feedback)
    return feedback


@router.get("/me", response_model=list[FeedbackResponse])
def my_feedback(
    db: Session = Depends(get_db),
    current_user: UserResponse = Depends(get_current_user),
    limit: int = Query(10, ge=1, le=50),
):
    return db.query(Feedback).filter(Feedback.user_id == current_user.id).order_by(Feedback.id.desc()).limit(limit).all()


@router.get("/summary", response_model=FeedbackSummary)
def feedback_summary(
    db: Session = Depends(get_db),
    current_admin: UserResponse = Depends(get_current_admin),
):
    count, average = db.query(func.count(Feedback.id), func.avg(Feedback.rating)).one()
    recent = db.query(Feedback).order_by(Feedback.id.desc()).limit(10).all()
    return {"count": count, "average_rating": round(float(average), 2) if average is not None else None, "recent": recent}
