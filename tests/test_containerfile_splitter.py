"""Tests for ContainerfileSplitter class."""

import hashlib
from pathlib import Path

import pytest

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from buildah_cache_helper import ContainerfileSplitter


class TestContainerfileSplitterInit:
    """Tests for ContainerfileSplitter initialization."""

    def test_load_valid_containerfile(self, sample_containerfile):
        """Test loading a valid Containerfile."""
        splitter = ContainerfileSplitter(str(sample_containerfile), 10)
        assert len(splitter.lines) > 0
        assert splitter.split_line == 10

    def test_load_nonexistent_file(self, tmp_path):
        """Test loading a non-existent file raises FileNotFoundError."""
        with pytest.raises(FileNotFoundError) as exc_info:
            ContainerfileSplitter(str(tmp_path / "nonexistent"), 5)
        assert "not found" in str(exc_info.value)

    def test_split_line_zero_invalid(self, sample_containerfile):
        """Test that split line 0 raises ValueError."""
        with pytest.raises(ValueError) as exc_info:
            ContainerfileSplitter(str(sample_containerfile), 0)
        assert "out of range" in str(exc_info.value)

    def test_split_line_negative_invalid(self, sample_containerfile):
        """Test that negative split line raises ValueError."""
        with pytest.raises(ValueError) as exc_info:
            ContainerfileSplitter(str(sample_containerfile), -1)
        assert "out of range" in str(exc_info.value)

    def test_split_line_beyond_file_length(self, minimal_containerfile):
        """Test that split line beyond file length raises ValueError."""
        # Minimal containerfile has 3 lines, so split at 3 or more should fail
        with pytest.raises(ValueError) as exc_info:
            ContainerfileSplitter(str(minimal_containerfile), 3)
        assert "out of range" in str(exc_info.value)

    def test_split_line_at_last_line_invalid(self, minimal_containerfile):
        """Test that splitting at the very last line is invalid."""
        with pytest.raises(ValueError):
            ContainerfileSplitter(str(minimal_containerfile), 3)


class TestContainerfileSplitterGetFirstPart:
    """Tests for get_first_part method."""

    def test_get_first_part_basic(self, sample_containerfile):
        """Test getting first part of Containerfile."""
        splitter = ContainerfileSplitter(str(sample_containerfile), 5)
        first_part = splitter.get_first_part()

        lines = first_part.strip().split('\n')
        assert len(lines) == 5
        assert lines[0] == "FROM python:3.11-slim"

    def test_get_first_part_single_line(self, sample_containerfile):
        """Test getting first part with split at line 1."""
        splitter = ContainerfileSplitter(str(sample_containerfile), 1)
        first_part = splitter.get_first_part()

        assert first_part.strip() == "FROM python:3.11-slim"

    def test_get_first_part_preserves_newlines(self, sample_containerfile):
        """Test that first part preserves original newlines."""
        splitter = ContainerfileSplitter(str(sample_containerfile), 3)
        first_part = splitter.get_first_part()

        # Should have exactly 3 lines worth of content
        assert first_part.count('\n') == 3

    def test_get_first_part_includes_empty_lines(self, sample_containerfile):
        """Test that empty lines are included in first part."""
        splitter = ContainerfileSplitter(str(sample_containerfile), 4)
        first_part = splitter.get_first_part()

        # Line 3 in sample is empty
        lines = first_part.split('\n')
        assert lines[2] == ""  # Empty line


class TestContainerfileSplitterGetSecondPart:
    """Tests for get_second_part method."""

    def test_get_second_part_basic(self, sample_containerfile):
        """Test getting second part with new FROM instruction."""
        splitter = ContainerfileSplitter(str(sample_containerfile), 5)
        second_part = splitter.get_second_part("localhost/cache:abc123")

        lines = second_part.split('\n')
        assert lines[0] == "FROM localhost/cache:abc123"
        # Second part should start with content after line 5
        assert "gcc" in second_part or "RUN" in second_part

    def test_get_second_part_custom_base_image(self, sample_containerfile):
        """Test second part with custom base image tag."""
        splitter = ContainerfileSplitter(str(sample_containerfile), 3)
        base_image = "myregistry.com/myimage:v1.2.3"
        second_part = splitter.get_second_part(base_image)

        assert second_part.startswith(f"FROM {base_image}\n")

    def test_get_second_part_preserves_remaining_content(self, minimal_containerfile):
        """Test that second part contains all remaining lines."""
        splitter = ContainerfileSplitter(str(minimal_containerfile), 1)
        second_part = splitter.get_second_part("base:latest")

        # Should contain lines 2 and 3 from original
        assert 'echo "hello"' in second_part
        assert 'CMD ["sh"]' in second_part


class TestContainerfileSplitterHash:
    """Tests for get_first_part_hash method."""

    def test_hash_is_deterministic(self, sample_containerfile):
        """Test that same content produces same hash."""
        splitter1 = ContainerfileSplitter(str(sample_containerfile), 10)
        splitter2 = ContainerfileSplitter(str(sample_containerfile), 10)

        assert splitter1.get_first_part_hash() == splitter2.get_first_part_hash()

    def test_hash_changes_with_split_line(self, sample_containerfile):
        """Test that different split lines produce different hashes."""
        splitter1 = ContainerfileSplitter(str(sample_containerfile), 5)
        splitter2 = ContainerfileSplitter(str(sample_containerfile), 10)

        assert splitter1.get_first_part_hash() != splitter2.get_first_part_hash()

    def test_hash_is_16_characters(self, sample_containerfile):
        """Test that hash is truncated to 16 characters."""
        splitter = ContainerfileSplitter(str(sample_containerfile), 5)
        hash_value = splitter.get_first_part_hash()

        assert len(hash_value) == 16

    def test_hash_matches_manual_calculation(self, sample_containerfile):
        """Test hash matches manually calculated SHA256."""
        splitter = ContainerfileSplitter(str(sample_containerfile), 5)
        first_part = splitter.get_first_part()

        expected_hash = hashlib.sha256(first_part.encode()).hexdigest()[:16]
        assert splitter.get_first_part_hash() == expected_hash

    def test_hash_different_for_different_files(self, tmp_path):
        """Test that different files produce different hashes."""
        # Create two explicitly different files
        file1 = tmp_path / "Containerfile1"
        file1.write_text("FROM python:3.11\nRUN pip install flask\nCMD ['python']\n")

        file2 = tmp_path / "Containerfile2"
        file2.write_text("FROM alpine:latest\nRUN apk add curl\nCMD ['sh']\n")

        splitter1 = ContainerfileSplitter(str(file1), 2)
        splitter2 = ContainerfileSplitter(str(file2), 2)

        # Verify the content is actually different
        assert splitter1.get_first_part() != splitter2.get_first_part()
        assert splitter1.get_first_part_hash() != splitter2.get_first_part_hash()


class TestContainerfileSplitterEdgeCases:
    """Edge case tests for ContainerfileSplitter."""

    def test_containerfile_with_special_characters(self, tmp_path):
        """Test Containerfile with special characters."""
        content = """\
FROM alpine:latest
RUN echo "Hello $USER" && \\
    echo 'Special chars: !@#$%^&*()' && \\
    echo "Done"
CMD ["sh"]
"""
        containerfile = tmp_path / "Containerfile"
        containerfile.write_text(content)

        splitter = ContainerfileSplitter(str(containerfile), 2)
        first_part = splitter.get_first_part()

        assert "FROM alpine:latest" in first_part
        assert '$USER' in first_part

    def test_containerfile_with_unicode(self, tmp_path):
        """Test Containerfile with unicode characters."""
        content = """\
FROM alpine:latest
LABEL description="Test with unicode: 你好世界 🐳"
RUN echo "test"
CMD ["sh"]
"""
        containerfile = tmp_path / "Containerfile"
        containerfile.write_text(content, encoding='utf-8')

        splitter = ContainerfileSplitter(str(containerfile), 2)
        first_part = splitter.get_first_part()

        assert "你好世界" in first_part
        assert "🐳" in first_part

    def test_containerfile_path_object(self, sample_containerfile):
        """Test that Path objects work as input."""
        splitter = ContainerfileSplitter(sample_containerfile, 5)
        assert len(splitter.lines) > 0

    def test_split_preserves_line_continuations(self, tmp_path):
        """Test that line continuations are preserved correctly."""
        content = """\
FROM alpine:latest
RUN apt-get update && \\
    apt-get install -y \\
    curl \\
    wget
CMD ["sh"]
"""
        containerfile = tmp_path / "Containerfile"
        containerfile.write_text(content)

        splitter = ContainerfileSplitter(str(containerfile), 4)
        first_part = splitter.get_first_part()

        # Should include lines 1-4 with continuations intact
        assert "apt-get update" in first_part
        assert "apt-get install" in first_part
        assert "curl" in first_part
