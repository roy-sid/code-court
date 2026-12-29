
import asyncio
import io
import zipfile

import httpx
import pytest

from app.services import repository_service


def make_test_archive() -> bytes:
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "owner-repo-main/main.py",
            "print('hello')\n",
        )

    return buffer.getvalue()


class MockAsyncClient:
    def __init__(self, responses, requests):
        self.responses = responses
        self.requests = requests

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return None

    async def get(self, url, **kwargs):
        self.requests.append((url, kwargs))
        return self.responses.pop(0)


def mock_client(monkeypatch, responses):
    requests = []

    def client_factory(*args, **kwargs):
        return MockAsyncClient(responses.copy(), requests)

    monkeypatch.setattr(
        repository_service.httpx,
        "AsyncClient",
        client_factory,
    )

    return requests


def metadata_response():
    return httpx.Response(
        200,
        json={
            "private": False,
            "default_branch": "main",
        },
        request=httpx.Request(
            "GET",
            "https://api.github.com/repos/example/project",
        ),
    )


SHA = "a" * 40


def commit_response():
    return httpx.Response(
        200,
        text=SHA,
        request=httpx.Request(
            "GET",
            "https://api.github.com/repos/example/project/commits/main",
        ),
    )


def archive_response():
    return httpx.Response(
        200,
        content=make_test_archive(),
        request=httpx.Request(
            "GET",
            "https://api.github.com/repos/example/project/zipball/main",
        ),
    )


def test_github_token_is_sent_on_both_requests(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "test-token")

    requests = mock_client(
        monkeypatch,
        [metadata_response(), commit_response(), archive_response()],
    )

    result = asyncio.run(
        repository_service.fetch_github_repository(
            "https://github.com/example/project"
        )
    )

    assert result == {"main.py": "print('hello')\n"}
    assert result.commit_sha == SHA
    assert str(requests[2][0]).endswith(f"/zipball/{SHA}")
    assert len(requests) == 3

    for _, kwargs in requests:
        assert kwargs["headers"]["Authorization"] == "Bearer test-token"
        assert kwargs["headers"]["Accept"].startswith("application/vnd.github")
        assert (
            kwargs["headers"]["X-GitHub-Api-Version"]
            == "2022-11-28"
        )


def test_github_token_is_optional(monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)

    requests = mock_client(
        monkeypatch,
        [metadata_response(), commit_response(), archive_response()],
    )

    result = asyncio.run(
        repository_service.fetch_github_repository(
            "https://github.com/example/project"
        )
    )

    assert result == {"main.py": "print('hello')\n"}
    assert len(requests) == 3

    for _, kwargs in requests:
        assert "Authorization" not in kwargs["headers"]


def test_whitespace_only_token_is_treated_as_missing(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "   ")

    requests = mock_client(
        monkeypatch,
        [metadata_response(), commit_response(), archive_response()],
    )

    asyncio.run(
        repository_service.fetch_github_repository(
            "https://github.com/example/project"
        )
    )

    assert len(requests) == 3

    for _, kwargs in requests:
        assert "Authorization" not in kwargs["headers"]


def test_invalid_github_token_fails_without_unauthenticated_fallback(
    monkeypatch,
):
    monkeypatch.setenv("GITHUB_TOKEN", "invalid-token")

    unauthorized_response = httpx.Response(
        401,
        json={"message": "Bad credentials"},
        request=httpx.Request(
            "GET",
            "https://api.github.com/repos/example/project",
        ),
    )

    requests = mock_client(
        monkeypatch,
        [unauthorized_response],
    )

    with pytest.raises(repository_service.GitHubError) as exc_info:
        asyncio.run(
            repository_service.fetch_github_repository(
                "https://github.com/example/project"
            )
        )

    assert exc_info.value.code == "GITHUB_AUTH_FAILED"
    assert exc_info.value.status_code == 502
    assert exc_info.value.retryable is False
    assert len(requests) == 1


def test_github_rate_limit_response_is_classified():
    response = httpx.Response(
        403,
        headers={"X-RateLimit-Remaining": "0"},
        text='{"message":"API rate limit exceeded"}',
        request=httpx.Request(
            "GET",
            "https://api.github.com/repos/example/project",
        ),
    )

    with pytest.raises(repository_service.GitHubError) as exc_info:
        repository_service.check_github_response(response)

    assert exc_info.value.code == "GITHUB_RATE_LIMIT"
    assert exc_info.value.status_code == 429
    assert exc_info.value.retryable is True


def test_github_unauthorized_response_is_classified():
    response = httpx.Response(
        401,
        json={"message": "Bad credentials"},
        request=httpx.Request(
            "GET",
            "https://api.github.com/repos/example/project",
        ),
    )

    with pytest.raises(repository_service.GitHubError) as exc_info:
        repository_service.check_github_response(response)

    assert exc_info.value.code == "GITHUB_AUTH_FAILED"
    assert exc_info.value.retryable is False
