from fastapi import APIRouter, Depends, HTTPException, Response

from repositories.mentor_plans_repo import MentorPlansRepository
from ..dependencies import get_current_user


router = APIRouter(prefix="/api/mentor", tags=["mentor"])


@router.get("/access")
def list_mentor_access(response: Response, user_id: int = Depends(get_current_user)):
    response.headers["Cache-Control"] = "private, no-store"
    return MentorPlansRepository().list_access(str(user_id))


@router.get("/plans/{learner_id}")
def get_mentor_plan(learner_id: str, response: Response, user_id: int = Depends(get_current_user)):
    plan = MentorPlansRepository().get_plan(learner_id, str(user_id))
    if plan is None:
        raise HTTPException(status_code=404, detail="Shared plan not found")
    response.headers["Cache-Control"] = "private, no-store"
    return plan


@router.delete("/access/{mentor_id}", status_code=204)
def revoke_mentor_access(mentor_id: str, user_id: int = Depends(get_current_user)):
    if not MentorPlansRepository().revoke(str(user_id), mentor_id):
        raise HTTPException(status_code=404, detail="Mentor access not found")
    return Response(status_code=204)
