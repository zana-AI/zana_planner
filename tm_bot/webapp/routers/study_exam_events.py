from fastapi import APIRouter, Depends, Response

from repositories.study_exam_events_repo import StudyExamEventsRepository
from ..dependencies import get_current_user


router = APIRouter(prefix="/api/study-exams", tags=["study-exams"])


@router.get("")
def get_my_study_exams(response: Response, user_id: int = Depends(get_current_user)):
    response.headers["Cache-Control"] = "private, no-store"
    return StudyExamEventsRepository().list_for_user(str(user_id))
