from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from app.models.user import User


def create_user(db: Session, name: str, email: str, hashed_password: str) -> User | None:
    user = User(
        name=name,
        email=email.lower().strip(),
        hashed_password=hashed_password,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        # A concurrent registration may have committed after our email check.
        diag = getattr(exc.orig, "diag", None)
        if (getattr(exc.orig, "pgcode", None) == "23505"
                and getattr(diag, "table_name", None) == "users"
                and diag.constraint_name in {"ix_users_email", "users_email_key"}):
            return None
        if str(exc.orig) == "UNIQUE constraint failed: users.email":
            return None
        raise
    db.refresh(user)
    return user


def get_user_by_email(db: Session, email: str) -> User | None:
    return db.query(User).filter(User.email == email.lower().strip()).first()


def get_user_by_id(db: Session, user_id: int) -> User | None:
    return db.query(User).filter(User.id == user_id).first()
