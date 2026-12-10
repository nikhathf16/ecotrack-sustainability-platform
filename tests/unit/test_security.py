from app.core.security import hash_password, verify_password


def test_password_hashing_is_not_plaintext():
    password = "Sustainable1!"
    password_hash = hash_password(password)
    assert password_hash != password
    assert password_hash.startswith("$argon2")


def test_password_verification_accepts_correct_password():
    password_hash = hash_password("Sustainable1!")
    assert verify_password(password_hash, "Sustainable1!") is True


def test_password_verification_rejects_incorrect_password():
    password_hash = hash_password("Sustainable1!")
    assert verify_password(password_hash, "WrongPassword1!") is False
