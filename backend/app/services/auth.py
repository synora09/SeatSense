"""Prototype student registration and authentication service."""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Student
from app.schemas import (
    AuthTokenResponse,
    StudentLoginRequest,
    StudentProfile,
    StudentRegisterRequest,
)
from app.security import create_access_token, decode_access_token, hash_password, verify_password

bearer_scheme = HTTPBearer(auto_error=False)


def register_student(db: Session, payload: StudentRegisterRequest) -> AuthTokenResponse:
    """Register a new student account with PBKDF2-hashed password."""
    existing = db.scalar(
        select(Student).where(Student.roll_number == payload.roll_number)
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Student with roll number {payload.roll_number} already exists.",
        )

    student = Student(
        roll_number=payload.roll_number,
        display_name=payload.display_name,
        password_hash=hash_password(payload.password),
    )
    db.add(student)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Student with roll number {payload.roll_number} already exists.",
        ) from exc

    db.refresh(student)
    token = create_access_token(student.id, student.roll_number)
    return AuthTokenResponse(
        access_token=token,
        student=StudentProfile.model_validate(student),
    )


def login_student(db: Session, payload: StudentLoginRequest) -> AuthTokenResponse:
    """Authenticate a student by roll number and password."""
    student = db.scalar(
        select(Student).where(Student.roll_number == payload.roll_number)
    )
    if student is None or not verify_password(payload.password, student.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid roll number or password.",
        )

    token = create_access_token(student.id, student.roll_number)
    return AuthTokenResponse(
        access_token=token,
        student=StudentProfile.model_validate(student),
    )


def get_current_student(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> Student:
    """FastAPI dependency that resolves and validates the authenticated student."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
        )

    payload = decode_access_token(credentials.credentials)
    if payload is None or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
        )

    student = db.scalar(select(Student).where(Student.id == payload["sub"]))
    if student is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authenticated student account no longer exists.",
        )
    return student
