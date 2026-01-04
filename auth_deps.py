from datetime import datetime, timezone
from fastapi import HTTPException, status, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from db import get_db
from models import User, SessionToken

bearer_scheme = HTTPBearer()


def get_current_user(
    creds: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:

    token = creds.credentials.strip()

    st = db.query(SessionToken).filter(SessionToken.token == token).one_or_none()
    if not st:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token",
        )

    # expires_at との比較：naive と aware の問題を避けるため両方 aware に統一
    now = datetime.now(timezone.utc)
    expires_at_aware = st.expires_at
    if isinstance(expires_at_aware, datetime) and expires_at_aware.tzinfo is None:
        # naive の場合は UTC として扱う
        expires_at_aware = expires_at_aware.replace(tzinfo=timezone.utc)

    if expires_at_aware < now:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expired",
        )

    user = db.query(User).filter(User.id == st.user_id).one_or_none()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
        )

    return user
