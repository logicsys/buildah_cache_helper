#!/bin/bash
#
# Simple script to build a .deb package for bch
# Does not require full Debian build toolchain
#

set -e

VERSION="1.0.0"
PACKAGE="bch"
ARCH="all"
WORKDIR="$(pwd)"
BUILDDIR="${WORKDIR}/build-deb"
PKGDIR="${BUILDDIR}/${PACKAGE}_${VERSION}_${ARCH}"

echo "Building ${PACKAGE} ${VERSION}..."

# Clean previous build
rm -rf "${BUILDDIR}"
mkdir -p "${BUILDDIR}"

# Create package directory structure
mkdir -p "${PKGDIR}/DEBIAN"
mkdir -p "${PKGDIR}/usr/bin"
mkdir -p "${PKGDIR}/usr/share/man/man1"
mkdir -p "${PKGDIR}/usr/share/doc/${PACKAGE}"

# Install the main script
install -m 755 buildah_cache_helper.py "${PKGDIR}/usr/bin/bch"

# Install man page
if [ -f debian/bch.1 ]; then
    gzip -9 -c debian/bch.1 > "${PKGDIR}/usr/share/man/man1/bch.1.gz"
fi

# Install documentation
install -m 644 README.md "${PKGDIR}/usr/share/doc/${PACKAGE}/"

# Create copyright file
cat > "${PKGDIR}/usr/share/doc/${PACKAGE}/copyright" << 'EOF'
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
EOF

# Create changelog
cat > "${PKGDIR}/usr/share/doc/${PACKAGE}/changelog.Debian" << 'EOF'
bch (1.0.0-1) unstable; urgency=medium

  * Initial release.

 -- Your Name <your.email@example.com>  Wed, 08 Jan 2025 12:00:00 +0000
EOF
gzip -9 "${PKGDIR}/usr/share/doc/${PACKAGE}/changelog.Debian"

# Create DEBIAN/control
cat > "${PKGDIR}/DEBIAN/control" << EOF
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
EOF

# Calculate installed size (in KB)
INSTALLED_SIZE=$(du -sk "${PKGDIR}" | cut -f1)
echo "Installed-Size: ${INSTALLED_SIZE}" >> "${PKGDIR}/DEBIAN/control"

# Set correct permissions
find "${PKGDIR}" -type d -exec chmod 755 {} \;
find "${PKGDIR}/usr" -type f -exec chmod 644 {} \;
chmod 755 "${PKGDIR}/usr/bin/bch"

# Build the package
if command -v fakeroot &> /dev/null; then
    fakeroot dpkg-deb --build "${PKGDIR}"
else
    dpkg-deb --build "${PKGDIR}"
fi

# Move to current directory
mv "${BUILDDIR}/${PACKAGE}_${VERSION}_${ARCH}.deb" "${WORKDIR}/"

# Cleanup
rm -rf "${BUILDDIR}"

echo ""
echo "Package built successfully: ${PACKAGE}_${VERSION}_${ARCH}.deb"
echo ""
echo "Install with: sudo dpkg -i ${PACKAGE}_${VERSION}_${ARCH}.deb"
echo "Or with apt: sudo apt install ./${PACKAGE}_${VERSION}_${ARCH}.deb"
