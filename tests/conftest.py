"""Pytest fixtures for buildah_cache_helper tests."""

import os
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


@pytest.fixture
def sample_containerfile_content():
    """A sample Containerfile with 20 lines for testing splits."""
    return """\
FROM python:3.11-slim
LABEL maintainer="test@example.com"

# Install system dependencies
RUN apt-get update && apt-get install -y \\
    gcc \\
    libpq-dev \\
    && rm -rf /var/lib/apt/lists/*

# Set working directory
WORKDIR /app

# Install Python dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Run the application
CMD ["python", "app.py"]
"""


@pytest.fixture
def sample_containerfile(tmp_path, sample_containerfile_content):
    """Create a temporary Containerfile for testing."""
    containerfile = tmp_path / "Containerfile"
    containerfile.write_text(sample_containerfile_content)
    return containerfile


@pytest.fixture
def sample_dockerfile(tmp_path, sample_containerfile_content):
    """Create a temporary Dockerfile for testing."""
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text(sample_containerfile_content)
    return dockerfile


@pytest.fixture
def minimal_containerfile(tmp_path):
    """Create a minimal 3-line Containerfile."""
    content = """\
FROM alpine:latest
RUN echo "hello"
CMD ["sh"]
"""
    containerfile = tmp_path / "Containerfile"
    containerfile.write_text(content)
    return containerfile


@pytest.fixture
def empty_containerfile(tmp_path):
    """Create an empty Containerfile."""
    containerfile = tmp_path / "EmptyContainerfile"
    containerfile.write_text("")
    return containerfile


@pytest.fixture
def mock_subprocess_run():
    """Mock subprocess.run for buildah commands."""
    with patch('subprocess.run') as mock_run:
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout="",
            stderr=""
        )
        yield mock_run


@pytest.fixture
def mock_buildah_images_output():
    """Sample output from buildah images command."""
    return """\
localhost/buildah-cache-helper/Containerfile:abc123def456
localhost/myapp:latest
docker.io/library/python:3.11-slim
localhost/testimage:v1
"""


@pytest.fixture
def context_dir(tmp_path):
    """Create a temporary context directory with some files."""
    (tmp_path / "app.py").write_text("print('hello')")
    (tmp_path / "requirements.txt").write_text("flask==2.0.0")
    return tmp_path


@pytest.fixture
def complex_containerfile(tmp_path):
    """Create a more complex Containerfile with multi-stage build."""
    content = """\
# Build stage
FROM python:3.11-slim AS builder
WORKDIR /build
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Production stage
FROM python:3.11-slim
WORKDIR /app
COPY --from=builder /usr/local/lib/python3.11/site-packages /usr/local/lib/python3.11/site-packages
COPY . .
EXPOSE 8080
ENV PYTHONUNBUFFERED=1
ENTRYPOINT ["python"]
CMD ["app.py"]
"""
    containerfile = tmp_path / "Containerfile.multistage"
    containerfile.write_text(content)
    return containerfile
