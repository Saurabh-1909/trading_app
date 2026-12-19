"""Create and verify today's Kite access token without storing the API secret."""

from __future__ import annotations

from getpass import getpass
from pathlib import Path
import tomllib

from kiteconnect import KiteConnect


def main() -> int:
    secrets_path = Path(__file__).resolve().parents[1] / ".streamlit" / "secrets.toml"
    if not secrets_path.exists():
        print("Missing .streamlit/secrets.toml. Copy secrets.example.toml and set your Kite API key first.")
        return 1

    with secrets_path.open("rb") as secrets_file:
        kite_settings = tomllib.load(secrets_file).get("kite", {})
    api_key = str(kite_settings.get("api_key", "")).strip()
    if not api_key or api_key == "YOUR_KITE_CONNECT_API_KEY":
        print("Set the API key from your Kite Connect app in .streamlit/secrets.toml first.")
        return 1

    kite = KiteConnect(api_key=api_key)
    print("1. Open this URL and sign in to Kite:")
    print(kite.login_url())
    print("2. After authorization, copy request_token from the redirected URL.")
    print("Use the API secret belonging to this same API key.")
    api_secret = getpass("Kite API secret (input hidden): ").strip()
    request_token = getpass("Fresh request_token (input hidden): ").strip()
    if not api_secret or not request_token:
        print("API secret and request token are required.")
        return 1

    try:
        session = kite.generate_session(request_token, api_secret=api_secret)
        access_token = session["access_token"]
        kite.set_access_token(access_token)
        kite.profile()  # Verify the pair before asking the user to update Streamlit secrets.
    except Exception as exc:
        print(f"Kite token generation or verification failed ({type(exc).__name__}): {exc}")
        return 1

    print("\nVerified access token for this API key (copy it into [kite].access_token):")
    print(access_token)
    print("\nThe API secret was used only in this process and was not saved.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
