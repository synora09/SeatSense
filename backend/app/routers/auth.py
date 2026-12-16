"""Student prototype authentication endpoints."""

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Student
from app.schemas import (
    AuthTokenResponse,
    StudentLoginRequest,
    StudentProfile,
    StudentRegisterRequest,
)
from app.services import auth as auth_service

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.post(
    "/register",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
def register(
    payload: StudentRegisterRequest,
    db: Session = Depends(get_db),
) -> AuthTokenResponse:
    """Register a new student account."""
    return auth_service.register_student(db, payload)


@router.post("/login", response_model=AuthTokenResponse)
def login(
    payload: StudentLoginRequest,
    db: Session = Depends(get_db),
) -> AuthTokenResponse:
    """Authenticate an existing student account."""
    return auth_service.login_student(db, payload)


@router.get("/me", response_model=StudentProfile)
def me(current_student: Student = Depends(auth_service.get_current_student)) -> StudentProfile:
    """Return the currently authenticated student profile."""
    return StudentProfile.model_validate(current_student)
