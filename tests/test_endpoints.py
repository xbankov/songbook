import os

import requests


def test_health():
    response = requests.get("http://localhost:8000/api/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    # CI builds the images with APP_VERSION set; elsewhere any version will do.
    expected = os.environ.get("APP_VERSION")
    if expected:
        assert body["version"] == expected
    else:
        assert isinstance(body["version"], str) and body["version"]
