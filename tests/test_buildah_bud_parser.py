"""Tests for BuildahBudParser class."""

from pathlib import Path

import pytest

import sys
sys.path.insert(0, str(Path(__file__).parent.parent))

from buildah_cache_helper import BuildahBudParser


class TestBuildahBudParserContainerfile:
    """Tests for Containerfile argument parsing."""

    def test_parse_short_flag(self, sample_containerfile):
        """Test parsing -f flag."""
        args = ["-f", str(sample_containerfile), "."]
        parser = BuildahBudParser(args)

        assert parser.containerfile == str(sample_containerfile)

    def test_parse_long_flag(self, sample_containerfile):
        """Test parsing --file flag."""
        args = ["--file", str(sample_containerfile), "."]
        parser = BuildahBudParser(args)

        assert parser.containerfile == str(sample_containerfile)

    def test_parse_equals_short_flag(self, sample_containerfile):
        """Test parsing -f=path format."""
        args = [f"-f={sample_containerfile}", "."]
        parser = BuildahBudParser(args)

        assert parser.containerfile == str(sample_containerfile)

    def test_parse_equals_long_flag(self, sample_containerfile):
        """Test parsing --file=path format."""
        args = [f"--file={sample_containerfile}", "."]
        parser = BuildahBudParser(args)

        assert parser.containerfile == str(sample_containerfile)

    def test_default_containerfile_discovery(self, sample_containerfile):
        """Test that Containerfile is found by default."""
        context_dir = sample_containerfile.parent
        args = [str(context_dir)]
        parser = BuildahBudParser(args)

        assert parser.containerfile == str(sample_containerfile)

    def test_default_dockerfile_discovery(self, sample_dockerfile):
        """Test that Dockerfile is found when Containerfile doesn't exist."""
        context_dir = sample_dockerfile.parent
        args = [str(context_dir)]
        parser = BuildahBudParser(args)

        assert parser.containerfile == str(sample_dockerfile)

    def test_containerfile_preferred_over_dockerfile(self, tmp_path, sample_containerfile_content):
        """Test that Containerfile is preferred over Dockerfile."""
        (tmp_path / "Containerfile").write_text(sample_containerfile_content)
        (tmp_path / "Dockerfile").write_text("FROM different:image")

        args = [str(tmp_path)]
        parser = BuildahBudParser(args)

        assert "Containerfile" in parser.containerfile

    def test_no_containerfile_raises_error(self, tmp_path):
        """Test error when no Containerfile found."""
        # Create empty directory
        empty_dir = tmp_path / "empty"
        empty_dir.mkdir()

        with pytest.raises(ValueError) as exc_info:
            BuildahBudParser([str(empty_dir)])

        assert "No Containerfile specified" in str(exc_info.value)


class TestBuildahBudParserTags:
    """Tests for tag argument parsing."""

    def test_parse_single_tag_short(self, sample_containerfile):
        """Test parsing single -t flag."""
        args = ["-t", "myimage:latest", "-f", str(sample_containerfile), "."]
        parser = BuildahBudParser(args)

        assert parser.tags == ["myimage:latest"]

    def test_parse_single_tag_long(self, sample_containerfile):
        """Test parsing single --tag flag."""
        args = ["--tag", "myimage:v1", "-f", str(sample_containerfile), "."]
        parser = BuildahBudParser(args)

        assert parser.tags == ["myimage:v1"]

    def test_parse_multiple_tags(self, sample_containerfile):
        """Test parsing multiple tags."""
        args = [
            "-t", "myimage:latest",
            "-t", "myimage:v1.0",
            "--tag", "registry.com/myimage:prod",
            "-f", str(sample_containerfile), "."
        ]
        parser = BuildahBudParser(args)

        assert len(parser.tags) == 3
        assert "myimage:latest" in parser.tags
        assert "myimage:v1.0" in parser.tags
        assert "registry.com/myimage:prod" in parser.tags

    def test_parse_tag_equals_format(self, sample_containerfile):
        """Test parsing -t=value format."""
        args = ["-t=myimage:latest", "-f", str(sample_containerfile), "."]
        parser = BuildahBudParser(args)

        assert parser.tags == ["myimage:latest"]

    def test_no_tags_empty_list(self, sample_containerfile):
        """Test that no tags results in empty list."""
        args = ["-f", str(sample_containerfile), "."]
        parser = BuildahBudParser(args)

        assert parser.tags == []


class TestBuildahBudParserContext:
    """Tests for context directory parsing."""

    def test_parse_context_dir(self, sample_containerfile):
        """Test parsing context directory."""
        args = ["-f", str(sample_containerfile), "/path/to/context"]
        parser = BuildahBudParser(args)

        assert parser.context_dir == "/path/to/context"

    def test_default_context_dir(self, sample_containerfile):
        """Test default context directory is current dir."""
        args = ["-f", str(sample_containerfile)]
        parser = BuildahBudParser(args)

        assert parser.context_dir == "."

    def test_context_dir_with_trailing_slash(self, sample_containerfile):
        """Test context directory with trailing slash."""
        args = ["-f", str(sample_containerfile), "./build/"]
        parser = BuildahBudParser(args)

        assert parser.context_dir == "./build/"


class TestBuildahBudParserOtherArgs:
    """Tests for other argument passthrough."""

    def test_parse_build_args(self, sample_containerfile):
        """Test that --build-arg is captured."""
        args = [
            "--build-arg", "VERSION=1.0",
            "--build-arg", "DEBUG=true",
            "-f", str(sample_containerfile), "."
        ]
        parser = BuildahBudParser(args)

        assert "--build-arg" in parser.other_args
        assert "VERSION=1.0" in parser.other_args
        assert "DEBUG=true" in parser.other_args

    def test_parse_boolean_flags(self, sample_containerfile):
        """Test that boolean flags are captured."""
        args = [
            "--no-cache",
            "--squash",
            "--layers",
            "-f", str(sample_containerfile), "."
        ]
        parser = BuildahBudParser(args)

        assert "--no-cache" in parser.other_args
        assert "--squash" in parser.other_args
        assert "--layers" in parser.other_args

    def test_parse_platform_arg(self, sample_containerfile):
        """Test that --platform is captured."""
        args = [
            "--platform", "linux/amd64",
            "-f", str(sample_containerfile), "."
        ]
        parser = BuildahBudParser(args)

        assert "--platform" in parser.other_args
        assert "linux/amd64" in parser.other_args

    def test_parse_volume_args(self, sample_containerfile):
        """Test that --volume is captured."""
        args = [
            "--volume", "/host:/container:ro",
            "-v", "/another:/path",
            "-f", str(sample_containerfile), "."
        ]
        parser = BuildahBudParser(args)

        assert "--volume" in parser.other_args
        assert "/host:/container:ro" in parser.other_args

    def test_parse_env_args(self, sample_containerfile):
        """Test that --env is captured."""
        args = [
            "--env", "FOO=bar",
            "-e", "BAZ=qux",
            "-f", str(sample_containerfile), "."
        ]
        parser = BuildahBudParser(args)

        assert "--env" in parser.other_args
        assert "FOO=bar" in parser.other_args

    def test_tags_not_in_other_args(self, sample_containerfile):
        """Test that tags are not duplicated in other_args."""
        args = ["-t", "myimage:latest", "-f", str(sample_containerfile), "."]
        parser = BuildahBudParser(args)

        assert "-t" not in parser.other_args
        assert "myimage:latest" not in parser.other_args

    def test_file_not_in_other_args(self, sample_containerfile):
        """Test that file path is not in other_args."""
        args = ["-f", str(sample_containerfile), "."]
        parser = BuildahBudParser(args)

        assert "-f" not in parser.other_args
        assert str(sample_containerfile) not in parser.other_args


class TestBuildahBudParserComplexScenarios:
    """Tests for complex argument combinations."""

    def test_full_command_parsing(self, sample_containerfile):
        """Test parsing a full realistic command."""
        args = [
            "-t", "myregistry.com/myapp:latest",
            "-t", "myregistry.com/myapp:v1.2.3",
            "-f", str(sample_containerfile),
            "--build-arg", "VERSION=1.2.3",
            "--build-arg", "BUILD_DATE=2024-01-01",
            "--platform", "linux/amd64,linux/arm64",
            "--label", "org.label-schema.version=1.2.3",
            "--no-cache",
            "--layers",
            "./context"
        ]
        parser = BuildahBudParser(args)

        assert parser.containerfile == str(sample_containerfile)
        assert len(parser.tags) == 2
        assert parser.context_dir == "./context"
        assert "--build-arg" in parser.other_args
        assert "--no-cache" in parser.other_args

    def test_args_order_independent(self, sample_containerfile):
        """Test that argument order doesn't matter."""
        args1 = ["-f", str(sample_containerfile), "-t", "img:v1", "."]
        args2 = ["-t", "img:v1", ".", "-f", str(sample_containerfile)]
        args3 = [".", "-t", "img:v1", "-f", str(sample_containerfile)]

        parser1 = BuildahBudParser(args1)
        parser2 = BuildahBudParser(args2)
        parser3 = BuildahBudParser(args3)

        assert parser1.containerfile == parser2.containerfile == parser3.containerfile
        assert parser1.tags == parser2.tags == parser3.tags

    def test_empty_args_with_default_containerfile(self, sample_containerfile):
        """Test parsing with minimal args when Containerfile exists."""
        # When context is current dir and Containerfile exists
        import os
        original_dir = os.getcwd()
        try:
            os.chdir(sample_containerfile.parent)
            args = ["."]
            parser = BuildahBudParser(args)
            assert parser.containerfile is not None
            assert parser.context_dir == "."
        finally:
            os.chdir(original_dir)
