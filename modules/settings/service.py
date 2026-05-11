"""
Settings service — business logic for validation and connection testing.
No PySide6 dependency — pure logic, usable from anywhere.
"""

from core.config import get_config


def validate_tumblr_keys(consumer_key: str, consumer_secret: str,
                         oauth_token: str, oauth_secret: str) -> str | None:
    """
    Test Tumblr API credentials.
    Returns None on success, or an error message string on failure.
    """
    if not all([consumer_key, consumer_secret, oauth_token, oauth_secret]):
        return "Please enter all API keys first."

    try:
        import pytumblr
        client = pytumblr.TumblrRestClient(
            consumer_key, consumer_secret, oauth_token, oauth_secret
        )
        info = client.info()
        if info and 'user' in info:
            return None  # Success
        else:
            return "Authentication failed. Check your keys."
    except Exception as e:
        return f"Connection error: {str(e)}"


def get_tumblr_user_info() -> str:
    """Get the connected Tumblr username and blog list."""
    cfg = get_config()
    if not cfg.has_tumblr_keys:
        return "Not configured"

    try:
        import pytumblr
        client = pytumblr.TumblrRestClient(
            cfg.tumblr_consumer_key,
            cfg.tumblr_consumer_secret,
            cfg.tumblr_oauth_token,
            cfg.tumblr_oauth_secret,
        )
        info = client.info()
        if info and 'user' in info:
            name = info['user']['name']
            blogs = ', '.join([b['name'] for b in info['user']['blogs'][:3]])
            return f"Connected as: {name}\nBlogs: {blogs}"
    except Exception:
        pass
    return "Connection failed"


def get_gemini_status() -> str:
    """Get the Gemini API key status."""
    cfg = get_config()
    if cfg.ai_enabled and cfg.has_gemini_key:
        return "● Ready"
    elif cfg.ai_enabled and not cfg.has_gemini_key:
        return "● API key missing"
    else:
        return "● Disabled"