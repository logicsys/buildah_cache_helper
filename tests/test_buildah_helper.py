"""Tests for BuildahHelper class."""

import subprocess
from pathlib import Path
from unittest.mock import MagicMock, patch, call

import pytest

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from buildah_cache_helper import BuildahHelper


class TestBuildahHelperInit:
    """Tests for BuildahHelper initialization."""

    def test_init_default_verbose(self):
        """Test default verbose setting is False."""
        helper = BuildahHelper()
        assert helper.verbose is False

    def test_init_verbose_true(self):
        """Test verbose can be set to True."""
        helper = BuildahHelper(verbose=True)
        assert helper.verbose is True


class TestBuildahHelperGetExistingImages:
    """Tests for get_existing_images method."""

    def test_get_existing_images_success(self, mock_buildah_images_output):
        """Test getting existing images successfully."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0,
                stdout=mock_buildah_images_output
            )

            helper = BuildahHelper()
            images = helper.get_existing_images()

            assert "localhost/buildah-cache-helper/Containerfile:abc123def456" in images
            assert "localhost/myapp:latest" in images
            assert "docker.io/library/python:3.11-slim" in images
            assert "localhost/testimage:v1" in images

    def test_get_existing_images_command(self):
        """Test correct command is called."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="")

            helper = BuildahHelper()
            helper.get_existing_images()

            mock_run.assert_called_once()
            args = mock_run.call_args[0][0]
            assert args == ["buildah", "images", "--format", "{{.Name}}:{{.Tag}}"]

    def test_get_existing_images_failure(self):
        """Test handling of command failure."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(returncode=1, stdout="")

            helper = BuildahHelper()
            images = helper.get_existing_images()

            assert images == set()

    def test_get_existing_images_filters_none(self):
        """Test that <none>:<none> entries are filtered."""
        output = """\
localhost/myapp:latest
<none>:<none>
localhost/other:v1
"""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout=output)

            helper = BuildahHelper()
            images = helper.get_existing_images()

            assert "<none>:<none>" not in images
            assert len(images) == 2

    def test_get_existing_images_empty_output(self):
        """Test handling of empty output."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="")

            helper = BuildahHelper()
            images = helper.get_existing_images()

            assert images == set()


class TestBuildahHelperImageExists:
    """Tests for image_exists method."""

    def test_image_exists_true(self, mock_buildah_images_output):
        """Test detecting existing image."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0,
                stdout=mock_buildah_images_output
            )

            helper = BuildahHelper()
            assert helper.image_exists("localhost/myapp:latest") is True

    def test_image_exists_false(self, mock_buildah_images_output):
        """Test detecting non-existing image."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0,
                stdout=mock_buildah_images_output
            )

            helper = BuildahHelper()
            assert helper.image_exists("nonexistent:image") is False

    def test_image_exists_exact_match_required(self, mock_buildah_images_output):
        """Test that partial matches don't count."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(
                returncode=0,
                stdout=mock_buildah_images_output
            )

            helper = BuildahHelper()
            # "myapp" alone shouldn't match "localhost/myapp:latest"
            assert helper.image_exists("myapp") is False
            assert helper.image_exists("localhost/myapp") is False


class TestBuildahHelperGetCacheImageTag:
    """Tests for get_cache_image_tag method."""

    def test_cache_image_tag_format(self):
        """Test cache image tag format."""
        helper = BuildahHelper()
        tag = helper.get_cache_image_tag("abc123", "Containerfile")

        assert tag.startswith("localhost/")
        assert BuildahHelper.CACHE_PREFIX in tag
        assert "abc123" in tag

    def test_cache_image_tag_sanitizes_name(self):
        """Test that special characters are sanitized."""
        helper = BuildahHelper()
        tag = helper.get_cache_image_tag("abc123", "path/to/Containerfile.prod")

        assert "/" not in tag.split("/")[-1].split(":")[0] or "path_to" in tag
        assert "." not in tag.split(":")[-1]

    def test_cache_image_tag_different_hashes(self):
        """Test different hashes produce different tags."""
        helper = BuildahHelper()
        tag1 = helper.get_cache_image_tag("abc123", "Containerfile")
        tag2 = helper.get_cache_image_tag("def456", "Containerfile")

        assert tag1 != tag2


class TestBuildahHelperBuildImage:
    """Tests for build_image method."""

    def test_build_image_success(self, context_dir):
        """Test successful image build."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(returncode=0)

            helper = BuildahHelper()
            result = helper.build_image(
                "FROM alpine:latest\nRUN echo test",
                str(context_dir),
                "test:latest"
            )

            assert result is True
            mock_run.assert_called_once()

    def test_build_image_failure(self, context_dir):
        """Test failed image build."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(returncode=1)

            helper = BuildahHelper()
            result = helper.build_image(
                "FROM alpine:latest",
                str(context_dir),
                "test:latest"
            )

            assert result is False

    def test_build_image_command_structure(self, context_dir):
        """Test that correct buildah command is constructed."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(returncode=0)

            helper = BuildahHelper()
            helper.build_image(
                "FROM alpine:latest",
                str(context_dir),
                "myimage:v1"
            )

            args = mock_run.call_args[0][0]
            assert args[0] == "buildah"
            assert args[1] == "bud"
            assert "-f" in args
            assert "-t" in args
            assert "myimage:v1" in args
            assert str(context_dir) == args[-1]

    def test_build_image_with_extra_args(self, context_dir):
        """Test build with extra arguments."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(returncode=0)

            helper = BuildahHelper()
            helper.build_image(
                "FROM alpine:latest",
                str(context_dir),
                "test:latest",
                extra_args=["--no-cache", "--build-arg", "FOO=bar"]
            )

            args = mock_run.call_args[0][0]
            assert "--no-cache" in args
            assert "--build-arg" in args
            assert "FOO=bar" in args

    def test_build_image_creates_temp_file(self, context_dir):
        """Test that a temporary Containerfile is created."""
        import os
        temp_files_before = set()

        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(returncode=0)

            helper = BuildahHelper()
            helper.build_image(
                "FROM alpine:latest\nRUN echo test",
                str(context_dir),
                "test:latest"
            )

            # Check that -f argument points to a file path
            args = mock_run.call_args[0][0]
            f_index = args.index("-f")
            temp_file_path = args[f_index + 1]
            assert ".Containerfile" in temp_file_path

    def test_build_image_temp_file_cleaned_up(self, context_dir):
        """Test that temporary Containerfile is cleaned up."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(returncode=0)

            helper = BuildahHelper()
            helper.build_image(
                "FROM alpine:latest",
                str(context_dir),
                "test:latest"
            )

            args = mock_run.call_args[0][0]
            f_index = args.index("-f")
            temp_file_path = args[f_index + 1]

            # File should be deleted after build
            assert not Path(temp_file_path).exists()

    def test_build_image_temp_file_cleaned_up_on_failure(self, context_dir):
        """Test temp file cleanup even on build failure."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(returncode=1)

            helper = BuildahHelper()
            helper.build_image(
                "FROM alpine:latest",
                str(context_dir),
                "test:latest"
            )

            args = mock_run.call_args[0][0]
            f_index = args.index("-f")
            temp_file_path = args[f_index + 1]

            # File should still be deleted
            assert not Path(temp_file_path).exists()


class TestBuildahHelperVerbose:
    """Tests for verbose output."""

    def test_verbose_prints_command(self, context_dir, capsys):
        """Test that verbose mode prints commands."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="")

            helper = BuildahHelper(verbose=True)
            helper.get_existing_images()

            captured = capsys.readouterr()
            assert "[CMD]" in captured.err
            assert "buildah" in captured.err

    def test_non_verbose_no_output(self, context_dir, capsys):
        """Test that non-verbose mode doesn't print commands."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="")

            helper = BuildahHelper(verbose=False)
            helper.get_existing_images()

            captured = capsys.readouterr()
            assert "[CMD]" not in captured.err
