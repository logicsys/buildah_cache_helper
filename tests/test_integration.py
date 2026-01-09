"""Integration tests for buildah_cache_helper main workflow."""

import subprocess
import sys
from io import StringIO
from pathlib import Path
from unittest.mock import MagicMock, patch, call

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent))

from buildah_cache_helper import main, ContainerfileSplitter, BuildahHelper


class TestMainDryRun:
    """Tests for main() with --dry-run flag."""

    def test_dry_run_shows_split_info(self, sample_containerfile, capsys):
        """Test dry run shows split information."""
        with patch.object(sys, 'argv', [
            'buildah_cache_helper.py',
            '--split-at', '5',
            '--dry-run',
            '-t', 'test:latest',
            '-f', str(sample_containerfile),
            '.'
        ]):
            with pytest.raises(SystemExit) as exc_info:
                main()

            assert exc_info.value.code == 0

            captured = capsys.readouterr()
            assert "[DRY-RUN]" in captured.out
            assert "Cache image:" in captured.out
            assert "First part" in captured.out
            assert "Second part" in captured.out

    def test_dry_run_no_subprocess_calls(self, sample_containerfile):
        """Test dry run doesn't call subprocess for builds."""
        with patch('subprocess.run') as mock_run:
            mock_run.return_value = MagicMock(returncode=0, stdout="")

            with patch.object(sys, 'argv', [
                'buildah_cache_helper.py',
                '--split-at', '5',
                '--dry-run',
                '-t', 'test:latest',
                '-f', str(sample_containerfile),
                '.'
            ]):
                with pytest.raises(SystemExit):
                    main()

            # No buildah bud commands should be called
            for call_args in mock_run.call_args_list:
                args = call_args[0][0]
                assert not (args[0] == "buildah" and args[1] == "bud")


class TestMainCacheWorkflow:
    """Tests for main() caching workflow."""

    def test_builds_cache_when_not_exists(self, sample_containerfile, context_dir, capsys):
        """Test that cache is built when it doesn't exist."""
        build_calls = []

        def mock_run_side_effect(cmd, **kwargs):
            result = MagicMock()
            if "images" in cmd:
                result.returncode = 0
                result.stdout = ""  # No existing images
            elif "bud" in cmd:
                build_calls.append(cmd)
                result.returncode = 0
            else:
                result.returncode = 0
            return result

        with patch('subprocess.run', side_effect=mock_run_side_effect):
            with patch.object(sys, 'argv', [
                'buildah_cache_helper.py',
                '--split-at', '5',
                '-t', 'myimage:latest',
                '-f', str(sample_containerfile),
                str(context_dir)
            ]):
                main()

        # Should have 2 build calls: cache and final
        assert len(build_calls) == 2

        captured = capsys.readouterr()
        assert "Building cached base image" in captured.out

    def test_skips_cache_when_exists(self, sample_containerfile, context_dir, capsys):
        """Test that cache build is skipped when image exists."""
        # Calculate expected cache tag
        splitter = ContainerfileSplitter(str(sample_containerfile), 5)
        content_hash = splitter.get_first_part_hash()
        containerfile_name = Path(sample_containerfile).name
        helper = BuildahHelper()
        cache_tag = helper.get_cache_image_tag(content_hash, containerfile_name)

        build_calls = []

        def mock_run_side_effect(cmd, **kwargs):
            result = MagicMock()
            if "images" in cmd:
                result.returncode = 0
                result.stdout = cache_tag  # Cache exists
            elif "bud" in cmd:
                build_calls.append(cmd)
                result.returncode = 0
            else:
                result.returncode = 0
            return result

        with patch('subprocess.run', side_effect=mock_run_side_effect):
            with patch.object(sys, 'argv', [
                'buildah_cache_helper.py',
                '--split-at', '5',
                '-t', 'myimage:latest',
                '-f', str(sample_containerfile),
                str(context_dir)
            ]):
                main()

        # Should only have 1 build call (final image only)
        assert len(build_calls) == 1

        captured = capsys.readouterr()
        assert "Using existing cached base image" in captured.out

    def test_force_rebuild_ignores_cache(self, sample_containerfile, context_dir, capsys):
        """Test --force-rebuild rebuilds cache even when it exists."""
        splitter = ContainerfileSplitter(str(sample_containerfile), 5)
        content_hash = splitter.get_first_part_hash()
        containerfile_name = Path(sample_containerfile).name
        helper = BuildahHelper()
        cache_tag = helper.get_cache_image_tag(content_hash, containerfile_name)

        build_calls = []

        def mock_run_side_effect(cmd, **kwargs):
            result = MagicMock()
            if "images" in cmd:
                result.returncode = 0
                result.stdout = cache_tag  # Cache exists
            elif "bud" in cmd:
                build_calls.append(cmd)
                result.returncode = 0
            else:
                result.returncode = 0
            return result

        with patch('subprocess.run', side_effect=mock_run_side_effect):
            with patch.object(sys, 'argv', [
                'buildah_cache_helper.py',
                '--split-at', '5',
                '--force-rebuild',
                '-t', 'myimage:latest',
                '-f', str(sample_containerfile),
                str(context_dir)
            ]):
                main()

        # Should have 2 build calls despite cache existing
        assert len(build_calls) == 2

        captured = capsys.readouterr()
        assert "Force rebuilding" in captured.out


class TestMainErrorHandling:
    """Tests for main() error handling."""

    def test_invalid_split_line(self, minimal_containerfile, capsys):
        """Test error handling for invalid split line."""
        with patch.object(sys, 'argv', [
            'buildah_cache_helper.py',
            '--split-at', '100',  # Way too high
            '-t', 'test:latest',
            '-f', str(minimal_containerfile),
            '.'
        ]):
            with pytest.raises(SystemExit) as exc_info:
                main()

            assert exc_info.value.code == 1

        captured = capsys.readouterr()
        assert "[ERROR]" in captured.err
        assert "out of range" in captured.err

    def test_missing_containerfile(self, tmp_path, capsys):
        """Test error handling for missing Containerfile."""
        with patch.object(sys, 'argv', [
            'buildah_cache_helper.py',
            '--split-at', '5',
            '-t', 'test:latest',
            '-f', str(tmp_path / "nonexistent"),
            '.'
        ]):
            with pytest.raises(SystemExit) as exc_info:
                main()

            assert exc_info.value.code == 1

        captured = capsys.readouterr()
        assert "[ERROR]" in captured.err
        assert "not found" in captured.err

    def test_cache_build_failure(self, sample_containerfile, context_dir, capsys):
        """Test handling of cache build failure."""
        def mock_run_side_effect(cmd, **kwargs):
            result = MagicMock()
            if "images" in cmd:
                result.returncode = 0
                result.stdout = ""
            elif "bud" in cmd:
                result.returncode = 1  # Build fails
            else:
                result.returncode = 0
            return result

        with patch('subprocess.run', side_effect=mock_run_side_effect):
            with patch.object(sys, 'argv', [
                'buildah_cache_helper.py',
                '--split-at', '5',
                '-t', 'myimage:latest',
                '-f', str(sample_containerfile),
                str(context_dir)
            ]):
                with pytest.raises(SystemExit) as exc_info:
                    main()

                assert exc_info.value.code == 1

        captured = capsys.readouterr()
        assert "Failed to build cached base image" in captured.err

    def test_final_build_failure(self, sample_containerfile, context_dir, capsys):
        """Test handling of final image build failure."""
        call_count = [0]

        def mock_run_side_effect(cmd, **kwargs):
            result = MagicMock()
            if "images" in cmd:
                result.returncode = 0
                result.stdout = ""
            elif "bud" in cmd:
                call_count[0] += 1
                if call_count[0] == 1:
                    result.returncode = 0  # Cache build succeeds
                else:
                    result.returncode = 1  # Final build fails
            else:
                result.returncode = 0
            return result

        with patch('subprocess.run', side_effect=mock_run_side_effect):
            with patch.object(sys, 'argv', [
                'buildah_cache_helper.py',
                '--split-at', '5',
                '-t', 'myimage:latest',
                '-f', str(sample_containerfile),
                str(context_dir)
            ]):
                with pytest.raises(SystemExit) as exc_info:
                    main()

                assert exc_info.value.code == 1

        captured = capsys.readouterr()
        assert "Failed to build final image" in captured.err


class TestMainVerboseOutput:
    """Tests for verbose output."""

    def test_verbose_shows_details(self, sample_containerfile, context_dir, capsys):
        """Test verbose mode shows detailed information."""
        def mock_run_side_effect(cmd, **kwargs):
            result = MagicMock()
            result.returncode = 0
            result.stdout = ""
            return result

        with patch('subprocess.run', side_effect=mock_run_side_effect):
            with patch.object(sys, 'argv', [
                'buildah_cache_helper.py',
                '--split-at', '5',
                '--verbose',
                '-t', 'myimage:latest',
                '-f', str(sample_containerfile),
                str(context_dir)
            ]):
                main()

        captured = capsys.readouterr()
        assert "[INFO] Containerfile:" in captured.err
        assert "[INFO] Context:" in captured.err
        assert "[INFO] Tags:" in captured.err
        assert "[CMD]" in captured.err


class TestMainMultipleTags:
    """Tests for multiple tag handling."""

    def test_multiple_tags_applied(self, sample_containerfile, context_dir):
        """Test that multiple tags are handled correctly."""
        tag_calls = []

        def mock_run_side_effect(cmd, **kwargs):
            result = MagicMock()
            result.returncode = 0
            result.stdout = ""
            if "tag" in cmd:
                tag_calls.append(cmd)
            return result

        with patch('subprocess.run', side_effect=mock_run_side_effect):
            with patch.object(sys, 'argv', [
                'buildah_cache_helper.py',
                '--split-at', '5',
                '-t', 'myimage:latest',
                '-t', 'myimage:v1',
                '-t', 'registry.com/myimage:prod',
                '-f', str(sample_containerfile),
                str(context_dir)
            ]):
                main()

        # Should have tag commands for additional tags
        assert len(tag_calls) == 2  # 2 additional tags


class TestMainCustomCacheTag:
    """Tests for custom cache tag."""

    def test_custom_cache_tag_used(self, sample_containerfile, context_dir, capsys):
        """Test that custom cache tag is used."""
        custom_tag = "myregistry.com/custom-cache:v1"

        def mock_run_side_effect(cmd, **kwargs):
            result = MagicMock()
            result.returncode = 0
            result.stdout = ""
            return result

        with patch('subprocess.run', side_effect=mock_run_side_effect):
            with patch.object(sys, 'argv', [
                'buildah_cache_helper.py',
                '--split-at', '5',
                '--cache-tag', custom_tag,
                '-t', 'myimage:latest',
                '-f', str(sample_containerfile),
                str(context_dir)
            ]):
                main()

        captured = capsys.readouterr()
        assert custom_tag in captured.out


class TestMainNoArgs:
    """Tests for missing arguments."""

    def test_no_args_shows_help(self, capsys):
        """Test that no args shows help."""
        with patch.object(sys, 'argv', ['buildah_cache_helper.py', '--split-at', '5']):
            with pytest.raises(SystemExit) as exc_info:
                main()

            assert exc_info.value.code == 1


class TestEndToEndWorkflow:
    """End-to-end workflow tests."""

    def test_complete_workflow_new_cache(self, sample_containerfile, context_dir, capsys):
        """Test complete workflow when building new cache."""
        all_commands = []

        def mock_run_side_effect(cmd, **kwargs):
            all_commands.append(cmd)
            result = MagicMock()
            result.returncode = 0
            result.stdout = ""
            return result

        with patch('subprocess.run', side_effect=mock_run_side_effect):
            with patch.object(sys, 'argv', [
                'buildah_cache_helper.py',
                '--split-at', '10',
                '-t', 'myapp:latest',
                '-f', str(sample_containerfile),
                str(context_dir)
            ]):
                main()

        # Verify workflow order
        # 1. Check for existing images
        assert any("images" in str(cmd) for cmd in all_commands)

        # 2. Build cache image
        # 3. Build final image
        bud_calls = [cmd for cmd in all_commands if "bud" in cmd]
        assert len(bud_calls) == 2

        captured = capsys.readouterr()
        assert "Building cached base image" in captured.out
        assert "Building final image" in captured.out
        assert "Successfully built" in captured.out

    def test_workflow_preserves_build_args(self, sample_containerfile, context_dir):
        """Test that build args are passed through correctly."""
        build_commands = []

        def mock_run_side_effect(cmd, **kwargs):
            if "bud" in cmd:
                build_commands.append(cmd)
            result = MagicMock()
            result.returncode = 0
            result.stdout = ""
            return result

        with patch('subprocess.run', side_effect=mock_run_side_effect):
            with patch.object(sys, 'argv', [
                'buildah_cache_helper.py',
                '--split-at', '5',
                '-t', 'myapp:latest',
                '-f', str(sample_containerfile),
                '--build-arg', 'VERSION=1.0',
                '--build-arg', 'DEBUG=true',
                str(context_dir)
            ]):
                main()

        # Final build should have build args
        final_build = build_commands[-1]
        assert '--build-arg' in final_build
        assert 'VERSION=1.0' in final_build
        assert 'DEBUG=true' in final_build


class TestBudPrefixStripping:
    """Tests for stripping 'bud' and 'buildah bud' prefixes."""

    def test_bud_prefix_stripped(self, sample_containerfile, capsys):
        """Test that 'bud' prefix is stripped from args."""
        with patch.object(sys, 'argv', [
            'buildah_cache_helper.py',
            '--split-at', '5',
            '--dry-run',
            'bud',  # User includes 'bud' prefix
            '-t', 'test:latest',
            '-f', str(sample_containerfile),
            '.'
        ]):
            with pytest.raises(SystemExit) as exc_info:
                main()

            assert exc_info.value.code == 0

        captured = capsys.readouterr()
        assert "[DRY-RUN]" in captured.out

    def test_buildah_bud_prefix_stripped(self, sample_containerfile, capsys):
        """Test that 'buildah bud' prefix is stripped from args."""
        with patch.object(sys, 'argv', [
            'buildah_cache_helper.py',
            '--split-at', '5',
            '--dry-run',
            'buildah', 'bud',  # User includes 'buildah bud' prefix
            '-t', 'test:latest',
            '-f', str(sample_containerfile),
            '.'
        ]):
            with pytest.raises(SystemExit) as exc_info:
                main()

            assert exc_info.value.code == 0

        captured = capsys.readouterr()
        assert "[DRY-RUN]" in captured.out

    def test_no_prefix_still_works(self, sample_containerfile, capsys):
        """Test that commands without prefix still work."""
        with patch.object(sys, 'argv', [
            'buildah_cache_helper.py',
            '--split-at', '5',
            '--dry-run',
            '-t', 'test:latest',
            '-f', str(sample_containerfile),
            '.'
        ]):
            with pytest.raises(SystemExit) as exc_info:
                main()

            assert exc_info.value.code == 0

    def test_bud_prefix_with_full_command(self, sample_containerfile, context_dir):
        """Test full build with 'bud' prefix works correctly."""
        build_calls = []

        def mock_run_side_effect(cmd, **kwargs):
            result = MagicMock()
            if "images" in cmd:
                result.returncode = 0
                result.stdout = ""
            elif "bud" in cmd:
                build_calls.append(cmd)
                result.returncode = 0
            else:
                result.returncode = 0
            return result

        with patch('subprocess.run', side_effect=mock_run_side_effect):
            with patch.object(sys, 'argv', [
                'buildah_cache_helper.py',
                '--split-at', '5',
                'bud',  # User includes 'bud' prefix
                '-t', 'myimage:latest',
                '-f', str(sample_containerfile),
                str(context_dir)
            ]):
                main()

        # Should have 2 build calls (cache + final)
        assert len(build_calls) == 2


class TestIncrementalCacheBuilding:
    """Tests for incremental cache building when split point moves forward."""

    def test_finds_compatible_cache_and_builds_incrementally(self, sample_containerfile, context_dir, capsys):
        """Test that moving split point forward uses existing cache incrementally."""
        # First, create a splitter to get the hash at line 3
        from buildah_cache_helper import ContainerfileSplitter
        splitter = ContainerfileSplitter(str(sample_containerfile), 5)
        line_hashes = splitter.get_line_hashes()
        hash_at_3 = line_hashes[2]  # Hash of lines 1-3

        # Simulate existing cache at split point 3
        containerfile_name = Path(sample_containerfile).name
        helper = BuildahHelper()
        existing_cache_tag = helper.get_cache_image_tag(hash_at_3, containerfile_name)

        build_calls = []
        built_content = []

        def mock_run_side_effect(cmd, **kwargs):
            result = MagicMock()
            result.returncode = 0
            result.stdout = ""

            if "images" in cmd:
                # Return the existing cache at line 3
                result.stdout = existing_cache_tag
            elif "inspect" in cmd:
                # Return labels for the existing cache
                result.stdout = f"bch.content-hash={hash_at_3}\nbch.split-line=3\nbch.tool=buildah-cache-helper\n"
            elif "bud" in cmd:
                build_calls.append(cmd)
                # Capture the containerfile content
                for i, arg in enumerate(cmd):
                    if arg == "-f" and i + 1 < len(cmd):
                        try:
                            with open(cmd[i + 1], 'r') as f:
                                built_content.append(f.read())
                        except:
                            pass

            return result

        with patch('subprocess.run', side_effect=mock_run_side_effect):
            with patch.object(sys, 'argv', [
                'buildah_cache_helper.py',
                '--split-at', '5',  # Move from 3 to 5
                '-t', 'myimage:latest',
                '-f', str(sample_containerfile),
                str(context_dir)
            ]):
                main()

        captured = capsys.readouterr()

        # Should find the compatible cache
        assert "Found compatible cache" in captured.out
        assert "lines 1-3" in captured.out

        # Should build incrementally (lines 4-5)
        assert "Building incremental cache" in captured.out
        assert "lines 4-5" in captured.out

        # The incremental build should start FROM the existing cache
        assert len(built_content) >= 1
        incremental_build = built_content[0]
        assert incremental_build.startswith(f"FROM {existing_cache_tag}")

    def test_no_compatible_cache_builds_from_scratch(self, sample_containerfile, context_dir, capsys):
        """Test that without compatible cache, builds from scratch."""
        build_calls = []

        def mock_run_side_effect(cmd, **kwargs):
            result = MagicMock()
            result.returncode = 0
            result.stdout = ""

            if "images" in cmd:
                # No existing caches
                result.stdout = ""
            elif "bud" in cmd:
                build_calls.append(cmd)

            return result

        with patch('subprocess.run', side_effect=mock_run_side_effect):
            with patch.object(sys, 'argv', [
                'buildah_cache_helper.py',
                '--split-at', '5',
                '-t', 'myimage:latest',
                '-f', str(sample_containerfile),
                str(context_dir)
            ]):
                main()

        captured = capsys.readouterr()

        # Should NOT find compatible cache
        assert "Found compatible cache" not in captured.out

        # Should build from scratch
        assert "Building cached base image" in captured.out

    def test_incompatible_cache_ignored(self, sample_containerfile, context_dir, capsys):
        """Test that cache with different content is not used."""
        # Create a fake cache with wrong hash
        containerfile_name = Path(sample_containerfile).name
        helper = BuildahHelper()
        fake_cache_tag = helper.get_cache_image_tag("wronghash123456", containerfile_name)

        def mock_run_side_effect(cmd, **kwargs):
            result = MagicMock()
            result.returncode = 0
            result.stdout = ""

            if "images" in cmd:
                result.stdout = fake_cache_tag
            elif "inspect" in cmd:
                # Labels with wrong hash
                result.stdout = "bch.content-hash=wronghash123456\nbch.split-line=3\nbch.tool=buildah-cache-helper\n"
            return result

        with patch('subprocess.run', side_effect=mock_run_side_effect):
            with patch.object(sys, 'argv', [
                'buildah_cache_helper.py',
                '--split-at', '5',
                '-t', 'myimage:latest',
                '-f', str(sample_containerfile),
                str(context_dir)
            ]):
                main()

        captured = capsys.readouterr()

        # Should NOT find compatible cache (hash doesn't match)
        assert "Found compatible cache" not in captured.out

        # Should build from scratch
        assert "Building cached base image" in captured.out
