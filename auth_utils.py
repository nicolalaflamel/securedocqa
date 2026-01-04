# auth_utils.py
import bcrypt
import secrets


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def generate_token() -> str:
    # 32 bytes -> URL safe 43-44 chars程度。DBは64でOK
    return secrets.token_urlsafe(32)
