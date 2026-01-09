#!/bin/bash
#
# Build .deb package inside a container for clean, reproducible builds
# Supports: buildah, podman, docker (in order of preference)
#

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IMAGE="debian:bookworm-slim"
PACKAGE="bch"
ARCH="all"

# Extract version from pyproject.toml
VERSION=$(grep -E '^version\s*=' "${SCRIPT_DIR}/pyproject.toml" | head -1 | sed 's/.*"\(.*\)".*/\1/')
if [ -z "$VERSION" ]; then
    echo "Error: Could not extract version from pyproject.toml"
    exit 1
fi

# Detect container runtime
# Prefer podman for running containers (better volume support than buildah run)
detect_runtime() {
    if command -v podman &> /dev/null; then
        echo "podman"
    elif command -v docker &> /dev/null; then
        echo "docker"
    else
        echo ""
    fi
}

RUNTIME=$(detect_runtime)

if [ -z "$RUNTIME" ]; then
    echo "Error: No container runtime found. Install buildah, podman, or docker."
    exit 1
fi

echo "Using container runtime: ${RUNTIME}"
echo "Building ${PACKAGE} ${VERSION} in ${IMAGE}..."
echo ""

# Create the build script to run inside container
# VERSION, PACKAGE, ARCH are passed as environment variables
BUILD_SCRIPT='#!/bin/bash
set -e

apt-get update -qq
apt-get install -y -qq gzip > /dev/null

PKGDIR="/build/pkg/${PACKAGE}_${VERSION}_${ARCH}"

mkdir -p "${PKGDIR}/DEBIAN"
mkdir -p "${PKGDIR}/usr/bin"
mkdir -p "${PKGDIR}/usr/share/man/man1"
mkdir -p "${PKGDIR}/usr/share/doc/${PACKAGE}"

# Install main script with embedded version
cp /src/buildah_cache_helper.py "${PKGDIR}/usr/bin/bch"
# Replace dynamic version lookup with hardcoded version for installed package
sed -i "s/^VERSION = get_version()$/VERSION = \"${VERSION}\"/" "${PKGDIR}/usr/bin/bch"
chmod 755 "${PKGDIR}/usr/bin/bch"

# Install man page
if [ -f /src/debian/bch.1 ]; then
    gzip -9 -c /src/debian/bch.1 > "${PKGDIR}/usr/share/man/man1/bch.1.gz"
fi

# Install documentation
if [ -f /src/README.md ]; then
    install -m 644 /src/README.md "${PKGDIR}/usr/share/doc/${PACKAGE}/"
fi

# Create copyright
cat > "${PKGDIR}/usr/share/doc/${PACKAGE}/copyright" << '\''EOFCR'\''
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: bch
Source: https://github.com/example/buildah-cache-helper

Files: *
Copyright: 2025 Your Name <your.email@example.com>
License: MIT

License: MIT
 Permission is hereby granted, free of charge, to any person obtaining a copy
 of this software and associated documentation files (the "Software"), to deal
 in the Software without restriction, including without limitation the rights
 to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 copies of the Software, and to permit persons to whom the Software is
 furnished to do so, subject to the following conditions:
 .
 The above copyright notice and this permission notice shall be included in all
 copies or substantial portions of the Software.
 .
 THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 SOFTWARE.
EOFCR

# Create changelog
cat > "${PKGDIR}/usr/share/doc/${PACKAGE}/changelog.Debian" << '\''EOFCL'\''
bch (1.0.0-1) unstable; urgency=medium

  * Initial release.

 -- Your Name <your.email@example.com>  Wed, 08 Jan 2025 12:00:00 +0000
EOFCL
gzip -9 "${PKGDIR}/usr/share/doc/${PACKAGE}/changelog.Debian"

# Create control file
cat > "${PKGDIR}/DEBIAN/control" << EOFCTL
Package: ${PACKAGE}
Version: ${VERSION}
Section: devel
Priority: optional
Architecture: ${ARCH}
Depends: python3 (>= 3.10), buildah
Maintainer: Your Name <your.email@example.com>
Description: Buildah cache helper for faster container builds
 A transparent caching layer for buildah bud commands that speeds up
 container image builds by splitting Containerfiles and caching the
 stable base layers.
 .
 Features:
  - Splits Containerfiles at a specified line number
  - Caches the first part (stable base layers) as a separate image
  - Only rebuilds the second part on subsequent runs
  - Content-hash based cache detection
  - Full buildah bud argument passthrough
Homepage: https://github.com/example/buildah-cache-helper
EOFCTL

# Calculate and append installed size
INSTALLED_SIZE=$(du -sk "${PKGDIR}" | cut -f1)
echo "Installed-Size: ${INSTALLED_SIZE}" >> "${PKGDIR}/DEBIAN/control"

# Set permissions
find "${PKGDIR}" -type d -exec chmod 755 {} \;
find "${PKGDIR}/usr" -type f -exec chmod 644 {} \;
chmod 755 "${PKGDIR}/usr/bin/bch"

# Build package
dpkg-deb --build "${PKGDIR}" /output/

echo "Build complete!"
'

# Run build in container
$RUNTIME run --rm \
    -e "VERSION=${VERSION}" \
    -e "PACKAGE=${PACKAGE}" \
    -e "ARCH=${ARCH}" \
    -v "${SCRIPT_DIR}:/src:ro" \
    -v "${SCRIPT_DIR}:/output:rw" \
    "$IMAGE" \
    bash -c "$BUILD_SCRIPT"

DEB_FILE="${SCRIPT_DIR}/${PACKAGE}_${VERSION}_${ARCH}.deb"

# Wait briefly for file to appear (container filesystem sync)
sleep 1

if [ -f "$DEB_FILE" ]; then
    echo ""
    echo "========================================="
    echo "Package built successfully!"
    echo "========================================="
    echo ""
    echo "Output: ${DEB_FILE}"
    echo ""
    dpkg-deb --info "$DEB_FILE" 2>/dev/null || true
    echo ""
    echo "Contents:"
    dpkg-deb --contents "$DEB_FILE" 2>/dev/null || true
    echo ""
    echo "Install with:"
    echo "  sudo dpkg -i ${DEB_FILE}"
    echo "  # or"
    echo "  sudo apt install ./${PACKAGE}_${VERSION}_${ARCH}.deb"
else
    echo "Error: Package file not found at ${DEB_FILE}"
    echo "Checking current directory..."
    ls -la "${SCRIPT_DIR}"/*.deb 2>/dev/null || echo "No .deb files found"
    exit 1
fi
