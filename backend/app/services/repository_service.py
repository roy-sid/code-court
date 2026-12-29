
import io
import os
import re
import stat
import zipfile
from pathlib import PurePosixPath
from urllib.parse import urlparse

import httpx


MAX_ARCHIVE_SIZE = 10 * 1024 * 1024  # 10 MB
MAX_SOURCE_FILES = 100
MAX_FILE_SIZE = 500 * 1024  # 500 KB per file

IGNORED_DIRS = {
    ".git", ".venv", "venv", "__pycache__",
    "node_modules", "site-packages", "dist", "build",
}


class RepositoryError(Exception):
    pass


class RepositoryFiles(dict):
    """Path -> source, plus the commit the sources were downloaded from."""

    commit_sha: str | None = None


class GitHubError(Exception):
    """A GitHub API failure, already classified for the client."""

    def __init__(
        self,
        code: str,
        status_code: int,
        message: str,
        retryable: bool,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.message = message
        self.retryable = retryable


def check_github_response(response: httpx.Response) -> None:
    status = response.status_code

    if status < 300:
        return

    if status in (404, 409, 422):
        raise RepositoryError(
            "Repository not found, empty or not public."
        )

    if status == 401:
        raise GitHubError(
            "GITHUB_AUTH_FAILED",
            502,
            "GitHub authentication failed. Check the configured API token.",
            False,
        )

    if status == 429 or (
        status == 403
        and (
            response.headers.get("x-ratelimit-remaining") == "0"
            or "retry-after" in response.headers
            or "rate limit" in response.text.lower()
        )
    ):
        raise GitHubError(
            "GITHUB_RATE_LIMIT",
            429,
            "GitHub's rate limit was reached. Wait a few minutes and try again.",
            True,
        )

    if status in (403, 451):
        raise GitHubError(
            "REPO_FORBIDDEN",
            403,
            "GitHub refused access to this repository.",
            False,
        )

    if status >= 500 or status == 408:
        raise GitHubError(
            "GITHUB_UNAVAILABLE",
            502,
            "GitHub is temporarily unavailable. Try again.",
            True,
        )

    raise GitHubError(
        "BAD_REPO",
        400,
        "GitHub could not provide this repository.",
        False,
    )


def validate_github_url(url: str) -> tuple[str, str]:
    parsed = urlparse(url)

    if parsed.scheme != "https" or parsed.hostname != "github.com":
        raise RepositoryError(
            "Only public HTTPS GitHub repository URLs are supported."
        )

    parts = [
        part for part in parsed.path.strip("/").split("/") if part
    ]

    if len(parts) < 2:
        raise RepositoryError("Invalid GitHub repository URL.")

    owner, repo = parts[0], parts[1]
    repo = repo.removesuffix(".git")

    if not re.fullmatch(r"[A-Za-z0-9_.-]+", owner):
        raise RepositoryError("Invalid GitHub owner.")

    if not re.fullmatch(r"[A-Za-z0-9_.-]+", repo):
        raise RepositoryError("Invalid repository name.")

    return owner, repo


def extract_python_files(archive: bytes) -> dict[str, str]:
    MAX_TOTAL_UNCOMPRESSED_SIZE = 20 * 1024 * 1024  # 20 MB

    if len(archive) > MAX_ARCHIVE_SIZE:
        raise RepositoryError("Archive exceeds the 10 MB limit.")

    extracted = {}
    total_size = 0

    try:
        with zipfile.ZipFile(io.BytesIO(archive)) as zf:
            for info in zf.infolist():
                if info.is_dir():
                    continue

                path = PurePosixPath(info.filename)

                # Reject absolute paths and path traversal.
                if path.is_absolute() or ".." in path.parts:
                    continue

                # Ignore dependency and generated directories.
                if any(part in IGNORED_DIRS for part in path.parts):
                    continue

                # Only process Python source files.
                if path.suffix != ".py":
                    continue

                # Reject symbolic links.
                file_mode = info.external_attr >> 16
                if stat.S_ISLNK(file_mode):
                    continue

                # Enforce per-file and cumulative size limits.
                if info.file_size > MAX_FILE_SIZE:
                    continue

                if info.file_size == 0:
                    continue

                if total_size + info.file_size > MAX_TOTAL_UNCOMPRESSED_SIZE:
                    raise RepositoryError(
                        "Repository exceeds the 20 MB extracted-content limit."
                    )

                if len(extracted) >= MAX_SOURCE_FILES:
                    break

                content_bytes = zf.read(info)
                total_size += len(content_bytes)

                content = content_bytes.decode(
                    "utf-8",
                    errors="replace",
                )

                # Remove GitHub's top-level archive directory.
                relative_path = (
                    "/".join(path.parts[1:])
                    if len(path.parts) > 1
                    else path.name
                )

                if relative_path:
                    extracted[relative_path] = content

    except zipfile.BadZipFile as exc:
        raise RepositoryError("Invalid ZIP archive.") from exc

    if not extracted:
        raise RepositoryError("No eligible Python source files found.")

    return extracted


async def fetch_github_repository(url: str) -> dict[str, str]:
    owner, repo = validate_github_url(url)

    api_url = f"https://api.github.com/repos/{owner}/{repo}"

    headers = {
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }

    token = os.getenv("GITHUB_TOKEN", "").strip()

    if token:
        headers["Authorization"] = f"Bearer {token}"

    async with httpx.AsyncClient(timeout=20.0) as client:
        metadata_response = await client.get(
            api_url,
            headers=headers,
            follow_redirects=True,
        )

        check_github_response(metadata_response)

        try:
            metadata = metadata_response.json()
        except ValueError as exc:
            raise GitHubError(
                "GITHUB_UNAVAILABLE",
                502,
                "GitHub returned an unreadable response. Try again.",
                True,
            ) from exc

        if metadata.get("private"):
            raise RepositoryError(
                "Private repositories are not supported."
            )

        default_branch = metadata.get("default_branch")

        if not default_branch:
            raise RepositoryError(
                "Could not determine the repository's default branch."
            )

        # Resolve the branch first, then download that exact commit, so that a
        # push in between cannot make the recorded SHA differ from the source.
        commit_response = await client.get(
            f"{api_url}/commits/{default_branch}",
            headers={**headers, "Accept": "application/vnd.github.sha"},
            follow_redirects=True,
        )
        check_github_response(commit_response)
        commit_sha = commit_response.text.strip().lower()
        if not re.fullmatch(r"[0-9a-f]{40}", commit_sha):
            raise GitHubError(
                "GITHUB_UNAVAILABLE",
                502,
                "GitHub returned an unreadable response. Try again.",
                True,
            )

        archive_url = f"https://api.github.com/repos/{owner}/{repo}/zipball/{commit_sha}"

        archive_response = await client.get(
            archive_url,
            headers=headers,
            follow_redirects=True,
        )

        check_github_response(archive_response)

        if len(archive_response.content) > MAX_ARCHIVE_SIZE:
            raise RepositoryError(
                "Repository archive exceeds the 10 MB limit."
            )

        files = RepositoryFiles(extract_python_files(archive_response.content))
        files.commit_sha = commit_sha

    return files
