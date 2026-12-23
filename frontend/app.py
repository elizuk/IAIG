"""Investment Assistant user interface.

The page reads BACKEND_URL and calls the backend health endpoint over HTTP.
Inside Compose that address is http://backend:8000.
"""

import os

import requests
import streamlit as st

DEFAULT_BACKEND_URL = "http://backend:8000"
HEALTH_TIMEOUT_SECONDS = 3.0


def backend_status(backend_url: str, timeout: float = HEALTH_TIMEOUT_SECONDS) -> tuple[bool, str]:
    """Return whether the backend health endpoint reports status ok."""
    health_url = f"{backend_url.rstrip('/')}/health"
    # Ignore HTTP_PROXY so Docker service names and localhost are reached directly.
    session = requests.Session()
    session.trust_env = False
    try:
        response = session.get(health_url, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
    except requests.Timeout:
        return False, "The backend did not respond in time."
    except requests.RequestException:
        return False, "The backend is unavailable."
    except ValueError:
        return False, "The backend returned a response that is not JSON."

    if isinstance(payload, dict) and payload.get("status") == "ok":
        return True, "The backend is available."
    return False, "The backend responded with an unexpected health payload."


st.set_page_config(page_title="Investment Assistant")
st.title("Investment Assistant")
st.write(
    "This MVP shell shows whether the analysis API is reachable. "
    "Investment analysis screens will be added in a later stage. "
    "The interface talks to the backend only through HTTP."
)

st.header("Backend connection")
configured_url = os.environ.get("BACKEND_URL", DEFAULT_BACKEND_URL).strip() or DEFAULT_BACKEND_URL
is_available, status_message = backend_status(configured_url)
st.write(f"Configured URL: `{configured_url}`")
if is_available:
    st.success(status_message)
else:
    st.error(status_message)
