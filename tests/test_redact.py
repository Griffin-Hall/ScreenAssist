from screen_assist.redact import redact


def test_redacts_openai_key():
    assert "sk-" not in redact("key is sk-abc123def456ghi789jkl012")
    assert "[REDACTED:openai_key]" in redact("key is sk-abc123def456ghi789jkl012")


def test_redacts_anthropic_key():
    out = redact("token sk-ant-api03-abcdefghij1234567890")
    assert "[REDACTED:anthropic_key]" in out


def test_redacts_aws_key():
    assert "[REDACTED:aws_key]" in redact("id AKIAIOSFODNN7EXAMPLE done")


def test_redacts_github_token():
    out = redact("ghp_abcdefghijklmnopqrstuvwxyz0123456789")
    assert "[REDACTED:github_token]" in out


def test_redacts_bearer_token():
    out = redact("Authorization: Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9")
    assert "[REDACTED:bearer_token]" in out


def test_redacts_luhn_valid_card():
    out = redact("pay with 4111 1111 1111 1111 today")
    assert "[REDACTED:card_number]" in out
    assert "4111" not in out


def test_keeps_luhn_invalid_number():
    text = "order id 1234 5678 9012 3456 shipped"  # fails Luhn
    assert redact(text) == text


def test_plain_text_untouched():
    text = "The quick brown fox jumps over the lazy dog."
    assert redact(text) == text
