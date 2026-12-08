from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class FeedbackCreate(BaseModel):
    rating: int = Field(ge=1, le=5)
    comment: str = Field(min_length=3, max_length=1000)

    model_config = ConfigDict(extra="forbid")

    @field_validator("comment")
    @classmethod
    def nonblank_comment(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 3:
            raise ValueError("Напишите хотя бы 3 символа")
        return value


class FeedbackResponse(FeedbackCreate):
    id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AdminFeedbackResponse(FeedbackResponse):
    user_id: int | None


class FeedbackSummary(BaseModel):
    count: int
    average_rating: float | None
    recent: list[AdminFeedbackResponse]
