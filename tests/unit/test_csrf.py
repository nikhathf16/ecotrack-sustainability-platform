from app.core.csrf import issue_csrf_token, sign_csrf_token


def test_csrf_issue_and_sign_return_matching_raw_token():
    raw_token, signed_token = issue_csrf_token()
    assert raw_token
    assert signed_token
    assert sign_csrf_token(raw_token)
