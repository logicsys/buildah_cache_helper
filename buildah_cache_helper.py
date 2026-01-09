#!/usr/bin/env python3
"""
Buildah Cache Helper

A helper for buildah commands with transparent caching based on Containerfile splitting.
Splits a Containerfile at a specified line number, caches the first part, and only
rebuilds the second part on subsequent runs.

Usage:
    buildah_cache_helper.py --split-at LINE [buildah bud options...]

Example:
    buildah_cache_helper.py --split-at 15 -t myimage:latest -f Containerfile .
"""

import argparse
import hashlib
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional


def get_version() -> str:
    """Get version from pyproject.toml."""
    pyproject_path = Path(__file__).parent / "pyproject.toml"
    if pyproject_path.exists():
        content = pyproject_path.read_text()
        match = re.search(r'^version\s*=\s*"([^"]+)"', content, re.MULTILINE)
        if match:
            return match.group(1)
    return "unknown"


VERSION = get_version()


class Colors:
    """ANSI color codes for terminal output."""
    GREEN = '\033[92m'
    YELLOW = '\033[93m'
    RED = '\033[91m'
    CYAN = '\033[96m'
    BOLD = '\033[1m'
    RESET = '\033[0m'

    @classmethod
    def success(cls, text: str) -> str:
        return f"{cls.GREEN}{cls.BOLD}{text}{cls.RESET}"

    @classmethod
    def warning(cls, text: str) -> str:
        return f"{cls.YELLOW}{text}{cls.RESET}"

    @classmethod
    def error(cls, text: str) -> str:
        return f"{cls.RED}{cls.BOLD}{text}{cls.RESET}"

    @classmethod
    def info(cls, text: str) -> str:
        return f"{cls.CYAN}{text}{cls.RESET}"


class ContainerfileSplitter:
    """Handles splitting a Containerfile at a specified line number."""

    def __init__(self, containerfile_path: str, split_line: int):
        self.containerfile_path = Path(containerfile_path)
        self.split_line = split_line
        self.lines: list[str] = []
        self._load_containerfile()

    def _load_containerfile(self) -> None:
        """Load the Containerfile contents."""
        if not self.containerfile_path.exists():
            raise FileNotFoundError(f"Containerfile not found: {self.containerfile_path}")

        with open(self.containerfile_path, 'r') as f:
            self.lines = f.readlines()

        if self.split_line < 1 or self.split_line >= len(self.lines):
            raise ValueError(
                f"Split line {self.split_line} is out of range. "
                f"Containerfile has {len(self.lines)} lines (valid range: 1-{len(self.lines) - 1})"
            )

    def get_first_part(self) -> str:
        """Get the first part of the Containerfile (lines 1 to split_line inclusive)."""
        return ''.join(self.lines[:self.split_line])

    def get_second_part(self, base_image: str) -> str:
        """
        Get the second part of the Containerfile with a new FROM instruction.

        Args:
            base_image: The image tag to use as the base (the cached first part)
        """
        second_part_lines = self.lines[self.split_line:]
        return f"FROM {base_image}\n" + ''.join(second_part_lines)

    def get_first_part_hash(self) -> str:
        """Generate a hash of the first part for cache identification."""
        first_part = self.get_first_part()
        return hashlib.sha256(first_part.encode()).hexdigest()[:16]

    def get_line_hashes(self) -> list[str]:
        """Generate cumulative hashes for each line prefix.

        Returns a list where index i contains the hash of lines 0..i.
        This allows finding caches that are valid prefixes.
        """
        hashes = []
        cumulative = ""
        for line in self.lines[:self.split_line]:
            cumulative += line
            hashes.append(hashlib.sha256(cumulative.encode()).hexdigest()[:16])
        return hashes

    def get_lines_hash_at(self, line_count: int) -> str:
        """Get hash of the first N lines."""
        content = ''.join(self.lines[:line_count])
        return hashlib.sha256(content.encode()).hexdigest()[:16]


class BuildahHelper:
    """Handles buildah operations including cache checking and building."""

    CACHE_PREFIX = "buildah-cache-helper"

    def __init__(self, verbose: bool = False):
        self.verbose = verbose

    def _run_command(self, cmd: list[str], capture_output: bool = False) -> subprocess.CompletedProcess:
        """Run a command and optionally capture output."""
        if self.verbose:
            print(f"[CMD] {' '.join(shlex.quote(c) for c in cmd)}", file=sys.stderr)

        if capture_output:
            return subprocess.run(cmd, capture_output=True, text=True)
        return subprocess.run(cmd)

    def get_existing_images(self) -> set[str]:
        """Get a set of existing image names from buildah images."""
        result = self._run_command(
            ["buildah", "images", "--format", "{{.Name}}:{{.Tag}}"],
            capture_output=True
        )
        if result.returncode != 0:
            return set()

        images = set()
        for line in result.stdout.strip().split('\n'):
            if line and line != '<none>:<none>':
                images.add(line)
        return images

    def image_exists(self, image_tag: str) -> bool:
        """Check if an image with the given tag exists."""
        existing = self.get_existing_images()
        return image_tag in existing

    def get_cache_image_tag(self, content_hash: str, containerfile_name: str) -> str:
        """Generate a cache image tag based on content hash."""
        # Lowercase required for valid image names
        safe_name = containerfile_name.replace('/', '_').replace('.', '_').lower()
        return f"localhost/{self.CACHE_PREFIX}/{safe_name}:{content_hash}"

    def get_image_labels(self, image_tag: str) -> dict[str, str]:
        """Get labels from an image."""
        result = self._run_command(
            ["buildah", "inspect", "--format", "{{range $k, $v := .Docker.config.Labels}}{{$k}}={{$v}}\n{{end}}", image_tag],
            capture_output=True
        )
        if result.returncode != 0:
            return {}

        labels = {}
        for line in result.stdout.strip().split('\n'):
            if '=' in line:
                key, value = line.split('=', 1)
                labels[key] = value
        return labels

    def find_compatible_cache(self, containerfile_name: str, line_hashes: list[str]) -> Optional[tuple[str, int]]:
        """Find a cached image that is a valid prefix of the desired content.

        Args:
            containerfile_name: Name of the containerfile
            line_hashes: List of cumulative hashes for each line prefix

        Returns:
            Tuple of (image_tag, cached_line_count) if found, None otherwise
        """
        safe_name = containerfile_name.replace('/', '_').replace('.', '_').lower()
        prefix = f"localhost/{self.CACHE_PREFIX}/{safe_name}:"

        existing = self.get_existing_images()
        compatible_caches = []

        for image in existing:
            if not image.startswith(prefix):
                continue

            labels = self.get_image_labels(image)
            cached_hash = labels.get('bch.content-hash', '')
            cached_lines = labels.get('bch.split-line', '')

            if not cached_hash or not cached_lines:
                continue

            try:
                cached_line_count = int(cached_lines)
            except ValueError:
                continue

            # Check if this cache's hash matches our hash at that line count
            if cached_line_count <= len(line_hashes):
                expected_hash = line_hashes[cached_line_count - 1]
                if cached_hash == expected_hash:
                    compatible_caches.append((image, cached_line_count))

        if not compatible_caches:
            return None

        # Return the cache with the most lines (best match)
        return max(compatible_caches, key=lambda x: x[1])

    def build_image(
        self,
        containerfile_content: str,
        context_dir: str,
        tag: str,
        extra_args: list[str] = None,
        labels: dict[str, str] = None
    ) -> bool:
        """
        Build an image from Containerfile content.

        Args:
            containerfile_content: The Containerfile content to build
            context_dir: The build context directory
            tag: The image tag
            extra_args: Additional arguments to pass to buildah bud
            labels: Optional labels to add to the image

        Returns:
            True if build succeeded, False otherwise
        """
        extra_args = extra_args or []
        labels = labels or {}

        with tempfile.NamedTemporaryFile(mode='w', suffix='.Containerfile', delete=False) as f:
            f.write(containerfile_content)
            temp_containerfile = f.name

        try:
            cmd = ["buildah", "bud", "-f", temp_containerfile, "-t", tag]
            for key, value in labels.items():
                cmd.extend(["--label", f"{key}={value}"])
            cmd.extend(extra_args)
            cmd.append(context_dir)

            result = self._run_command(cmd)
            return result.returncode == 0
        finally:
            os.unlink(temp_containerfile)


class BuildahBudParser:
    """Parses buildah bud command arguments."""

    def __init__(self, args: list[str]):
        self.args = args
        self.containerfile: Optional[str] = None
        self.context_dir: str = "."
        self.tags: list[str] = []
        self.other_args: list[str] = []
        self._parse()

    def _parse(self) -> None:
        """Parse the buildah bud arguments."""
        i = 0
        while i < len(self.args):
            arg = self.args[i]

            # Handle -f / --file / -file (Containerfile path)
            if arg in ('-f', '--file', '-file'):
                if i + 1 < len(self.args):
                    self.containerfile = self.args[i + 1]
                    i += 2
                    continue
            elif arg.startswith('-f=') or arg.startswith('--file='):
                self.containerfile = arg.split('=', 1)[1]
                i += 1
                continue

            # Handle -t / --tag (image tag)
            if arg in ('-t', '--tag'):
                if i + 1 < len(self.args):
                    self.tags.append(self.args[i + 1])
                    i += 2
                    continue
            elif arg.startswith('-t=') or arg.startswith('--tag='):
                self.tags.append(arg.split('=', 1)[1])
                i += 1
                continue

            # Last argument is typically the context directory
            if i == len(self.args) - 1 and not arg.startswith('-'):
                self.context_dir = arg
                i += 1
                continue

            # Collect other arguments (skip known flags that take values)
            skip_next = arg in (
                '--authfile', '--cert-dir', '--creds', '--build-arg',
                '--cache-from', '--cache-to', '--cw', '--decryption-key',
                '--device', '--dns', '--dns-option', '--dns-search',
                '--env', '--from', '--group-add', '--hooks-dir',
                '--ignorefile', '--iidfile', '--isolation', '--label',
                '--layer-label', '--manifest', '--network', '--os',
                '--platform', '--pull', '--retry', '--retry-delay',
                '--runtime', '--runtime-flag', '--secret', '--security-opt',
                '--shm-size', '--sign-by', '--signature-policy', '--ssh',
                '--timestamp', '--ulimit', '--unsetenv', '--userns',
                '--userns-gid-map', '--userns-gid-map-group',
                '--userns-uid-map', '--userns-uid-map-user', '--volume',
                '--arch', '--variant', '--memory', '--memory-swap',
                '--cpu-period', '--cpu-quota', '--cpu-shares', '--cpuset-cpus',
                '--cpuset-mems'
            )

            self.other_args.append(arg)
            if skip_next and i + 1 < len(self.args):
                i += 1
                self.other_args.append(self.args[i])
            i += 1

        # Default Containerfile locations if not specified
        if not self.containerfile:
            for default in ('Containerfile', 'Dockerfile'):
                path = Path(self.context_dir) / default
                if path.exists():
                    self.containerfile = str(path)
                    break

            if not self.containerfile:
                raise ValueError(
                    "No Containerfile specified and no Containerfile/Dockerfile found in context"
                )


def main():
    parser = argparse.ArgumentParser(
        prog="bch",
        description=f"Buildah Cache Helper v{VERSION} - transparent caching via Containerfile splitting",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s --split-at 15 -t myimage:latest .
  %(prog)s --split-at 20 -f Containerfile -t myapp:v1 --build-arg FOO=bar .
  %(prog)s --split-at 10 --cache-tag mybase:cache -t final:latest -f Dockerfile .

  # 'bud' prefix is optional (stripped automatically):
  %(prog)s --split-at 15 bud -t myimage:latest .
  %(prog)s --split-at 15 buildah bud -t myimage:latest .

The split-at line number is 1-indexed and inclusive in the first part.
Lines 1 through split-at become the cached base image.
Lines after split-at become the final image built on top of the cached base.
        """
    )

    parser.add_argument(
        '--version', '-V',
        action='version',
        version=f'%(prog)s {VERSION}'
    )
    parser.add_argument(
        '--split-at',
        type=int,
        required=True,
        help='Line number to split the Containerfile at (1-indexed, inclusive in first part)'
    )
    parser.add_argument(
        '--cache-tag',
        type=str,
        default=None,
        help='Override the auto-generated cache image tag'
    )
    parser.add_argument(
        '--force-rebuild',
        action='store_true',
        help='Force rebuild of the cached first part even if it exists'
    )
    parser.add_argument(
        '--verbose', '-v',
        action='store_true',
        help='Show verbose output including commands being run'
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Show what would be done without actually building'
    )

    # Parse known args, rest are passed to buildah
    known_args, buildah_args = parser.parse_known_args()

    if not buildah_args:
        parser.print_help()
        sys.exit(1)

    # Strip 'bud' prefix if user included it (e.g., "bch --split-at 15 bud -t img .")
    # Also handle 'buildah bud' prefix for convenience
    if buildah_args and buildah_args[0] == 'buildah':
        buildah_args = buildah_args[1:]
    if buildah_args and buildah_args[0] == 'bud':
        buildah_args = buildah_args[1:]

    if not buildah_args:
        parser.print_help()
        sys.exit(1)

    try:
        # Parse the buildah bud arguments
        bud_parser = BuildahBudParser(buildah_args)

        if known_args.verbose:
            print(f"[INFO] Containerfile: {bud_parser.containerfile}", file=sys.stderr)
            print(f"[INFO] Context: {bud_parser.context_dir}", file=sys.stderr)
            print(f"[INFO] Tags: {bud_parser.tags}", file=sys.stderr)
            print(f"[INFO] Split at line: {known_args.split_at}", file=sys.stderr)

        # Split the Containerfile
        splitter = ContainerfileSplitter(bud_parser.containerfile, known_args.split_at)

        # Generate cache tag
        content_hash = splitter.get_first_part_hash()
        containerfile_name = Path(bud_parser.containerfile).name

        helper = BuildahHelper(verbose=known_args.verbose)

        if known_args.cache_tag:
            cache_image_tag = known_args.cache_tag
        else:
            cache_image_tag = helper.get_cache_image_tag(content_hash, containerfile_name)

        if known_args.verbose:
            print(f"[INFO] Cache image tag: {cache_image_tag}", file=sys.stderr)
            print(f"[INFO] Content hash: {content_hash}", file=sys.stderr)

        # Check if cached image exists
        cache_exists = helper.image_exists(cache_image_tag)

        # Generate line hashes for compatible cache lookup
        line_hashes = splitter.get_line_hashes()

        # Look for compatible cache if exact match not found
        compatible_cache = None
        if not cache_exists and not known_args.force_rebuild:
            compatible_cache = helper.find_compatible_cache(containerfile_name, line_hashes)

        if known_args.dry_run:
            print(f"[DRY-RUN] Cache image: {cache_image_tag}")
            print(f"[DRY-RUN] Cache exists: {cache_exists}")
            if compatible_cache:
                print(f"[DRY-RUN] Compatible cache found: {compatible_cache[0]} (lines 1-{compatible_cache[1]})")
            print(f"[DRY-RUN] Would rebuild cache: {not cache_exists or known_args.force_rebuild}")
            print(f"\n[DRY-RUN] First part ({known_args.split_at} lines):")
            print("-" * 40)
            print(splitter.get_first_part())
            print("-" * 40)
            print(f"\n[DRY-RUN] Second part (with FROM {cache_image_tag}):")
            print("-" * 40)
            print(splitter.get_second_part(cache_image_tag))
            print("-" * 40)
            sys.exit(0)

        # Cache labels for tracking
        cache_labels = {
            "bch.tool": "buildah-cache-helper",
            "bch.content-hash": content_hash,
            "bch.split-line": str(known_args.split_at),
        }

        # Filter out args that shouldn't apply to the cache build
        cache_build_args = [
            arg for arg in bud_parser.other_args
            if arg not in ('--no-cache', '--layers=false', '--squash')
        ]

        # Build first part if needed
        if not cache_exists or known_args.force_rebuild:
            if cache_exists:
                print(Colors.warning(f"[CACHE] Force rebuilding cached base image: {cache_image_tag}"))
                first_part = splitter.get_first_part()
            elif compatible_cache:
                # Build incrementally on top of compatible cache
                compat_tag, compat_lines = compatible_cache
                print(Colors.info(f"[CACHE] Found compatible cache: {compat_tag} (lines 1-{compat_lines})"))
                print(Colors.warning(f"[CACHE] Building incremental cache: lines {compat_lines + 1}-{known_args.split_at}"))

                # Create containerfile that builds on the compatible cache
                incremental_lines = splitter.lines[compat_lines:known_args.split_at]
                first_part = f"FROM {compat_tag}\n" + ''.join(incremental_lines)
            else:
                print(Colors.warning(f"[CACHE] Building cached base image: {cache_image_tag}"))
                first_part = splitter.get_first_part()

            success = helper.build_image(
                first_part,
                bud_parser.context_dir,
                cache_image_tag,
                cache_build_args,
                labels=cache_labels
            )

            if not success:
                print(Colors.error("[ERROR] Failed to build cached base image"), file=sys.stderr)
                sys.exit(1)

            print(Colors.info(f"[CACHE] Successfully built and cached: {cache_image_tag}"))
        else:
            print(Colors.success(f"[CACHE] Using existing cached base image: {cache_image_tag}"))

        # Build second part
        print(Colors.info(f"[BUILD] Building final image from cached base..."))

        second_part = splitter.get_second_part(cache_image_tag)

        # Build with all original tags
        final_tags = bud_parser.tags if bud_parser.tags else ["localhost/buildah-cache-helper-output:latest"]

        for i, tag in enumerate(final_tags):
            if i == 0:
                success = helper.build_image(
                    second_part,
                    bud_parser.context_dir,
                    tag,
                    bud_parser.other_args
                )
                if not success:
                    print(Colors.error(f"[ERROR] Failed to build final image: {tag}"), file=sys.stderr)
                    sys.exit(1)
            else:
                # Additional tags - just tag the existing image
                subprocess.run(["buildah", "tag", final_tags[0], tag])

        print(Colors.success(f"[BUILD] Successfully built: {', '.join(final_tags)}"))
        print(Colors.info(f"[INFO] Build complete. Cached base: {cache_image_tag}"))

    except FileNotFoundError as e:
        print(Colors.error(f"[ERROR] {e}"), file=sys.stderr)
        sys.exit(1)
    except ValueError as e:
        print(Colors.error(f"[ERROR] {e}"), file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        print(Colors.warning("\n[INTERRUPTED] Build cancelled"), file=sys.stderr)
        sys.exit(130)


if __name__ == "__main__":
    main()
