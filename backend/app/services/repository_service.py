
import io
import re
import zipfile
from pathlib import PurePosixPath
from urllib.parse import urlparse
import stat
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


def validate_github_url(url: str) -> tuple[str, str]:
    parsed = urlparse(url)

    if parsed.scheme != "https" or parsed.hostname != "github.com":
        raise RepositoryError("Only public HTTPS GitHub repository URLs are supported.")

    parts = [part for part in parsed.path.strip("/").split("/") if part]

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

                content = content_bytes.decode("utf-8", errors="replace")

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

    async with httpx.AsyncClient(timeout=20.0) as client:
        metadata_response = await client.get(
            api_url,
            headers={"Accept": "application/vnd.github+json"},
        )

        if metadata_response.status_code == 404:
            raise RepositoryError("Repository not found or not public.")

        metadata_response.raise_for_status()
        metadata = metadata_response.json()

        if metadata.get("private"):
            raise RepositoryError("Private repositories are not supported.")

        default_branch = metadata.get("default_branch")
        if not default_branch:
            raise RepositoryError("Could not determine the repository's default branch.")

        archive_url = (
            f"https://api.github.com/repos/{owner}/{repo}/zipball/"
            f"{default_branch}"
        )

        archive_response = await client.get(
            archive_url,
            follow_redirects=True,
        )
        archive_response.raise_for_status()

        if len(archive_response.content) > MAX_ARCHIVE_SIZE:
            raise RepositoryError("Repository archive exceeds the 10 MB limit.")

        files = extract_python_files(archive_response.content)

    return files