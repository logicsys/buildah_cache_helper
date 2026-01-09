# Buildah Cache Helper

A transparent caching layer for `buildah bud` commands that speeds up container image builds by splitting Containerfiles and caching the stable base layers.

## Problem

When building container images, the early layers (OS packages, system dependencies, language runtimes) rarely change, but buildah rebuilds them every time if any layer changes. This wastes time, especially in CI/CD pipelines.

## Solution

Buildah Cache Helper splits your Containerfile at a specified line number:

1. **First part** (lines 1 to N): Built once and cached as a separate image
2. **Second part** (lines N+1 to end): Built on top of the cached base image

On subsequent runs, if the first part hasn't changed (detected via content hash), only the second part is rebuilt.

## Installation

```bash
# Clone the repository
git clone <repo-url>
cd buildah_cache_helper

# Make executable
chmod +x buildah_cache_helper.py

# Optional: Install as a package
pip install -e .
```

### Requirements

- Python 3.10+
- buildah

## Usage

The tool accepts standard `buildah bud` arguments with an additional `--split-at` parameter:

```bash
./buildah_cache_helper.py --split-at LINE [buildah bud options...] CONTEXT
```

### Basic Examples

```bash
# Split at line 15, build with tag
./buildah_cache_helper.py --split-at 15 -t myimage:latest -f Containerfile .

# With build arguments
./buildah_cache_helper.py --split-at 20 -t myapp:v1 \
    --build-arg VERSION=1.0 \
    --build-arg DEBUG=false \
    -f Dockerfile .

# Multiple tags
./buildah_cache_helper.py --split-at 15 \
    -t myimage:latest \
    -t myimage:v1.2.3 \
    -t registry.example.com/myimage:prod \
    .
```

### Preview Mode

Use `--dry-run` to see how your Containerfile will be split without building:

```bash
./buildah_cache_helper.py --split-at 15 --dry-run -t myimage:latest -f Containerfile .
```

Output:
```
[DRY-RUN] Cache image: localhost/buildah-cache-helper/Containerfile:a1b2c3d4e5f6g7h8
[DRY-RUN] Cache exists: False
[DRY-RUN] Would rebuild cache: True

[DRY-RUN] First part (15 lines):
----------------------------------------
FROM python:3.11-slim
RUN apt-get update && apt-get install -y \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*
...
----------------------------------------

[DRY-RUN] Second part (with FROM localhost/buildah-cache-helper/Containerfile:a1b2c3d4e5f6g7h8):
----------------------------------------
FROM localhost/buildah-cache-helper/Containerfile:a1b2c3d4e5f6g7h8
COPY . .
RUN pip install -r requirements.txt
CMD ["python", "app.py"]
----------------------------------------
```

## CLI Options

| Option | Description |
|--------|-------------|
| `--split-at LINE` | **(Required)** Line number to split at (1-indexed, inclusive in first part) |
| `--cache-tag TAG` | Override the auto-generated cache image tag |
| `--force-rebuild` | Force rebuild of cached base even if it exists |
| `--verbose, -v` | Show detailed output including commands being run |
| `--dry-run` | Preview the split without building |

All standard `buildah bud` options are passed through:
- `-f, --file` - Containerfile path
- `-t, --tag` - Image tag(s)
- `--build-arg` - Build arguments
- `--platform` - Target platform
- `--no-cache` - Disable layer caching
- etc.

## How It Works

### Cache Key Generation

The cache image tag is generated from a SHA256 hash of the first part's content:

```
localhost/buildah-cache-helper/Containerfile:a1b2c3d4e5f6g7h8
         └─────────────────┘ └────────────┘ └──────────────┘
              prefix          filename        content hash
```

This means:
- Same first-part content = same cache tag = cache hit
- Any change to the first part = new hash = cache miss (rebuild)

### Build Process

```
┌─────────────────────────────────────────────────────────┐
│                    Original Containerfile                │
├─────────────────────────────────────────────────────────┤
│  1  FROM python:3.11-slim                               │
│  2  RUN apt-get update && apt-get install -y gcc        │
│  3  WORKDIR /app                                        │
│  4  COPY requirements.txt .                             │
│  5  RUN pip install -r requirements.txt    ← split here │
│ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ │
│  6  COPY . .                                            │
│  7  CMD ["python", "app.py"]                            │
└─────────────────────────────────────────────────────────┘
                           │
                           ▼
        ┌──────────────────┴──────────────────┐
        │                                      │
        ▼                                      ▼
┌───────────────────┐              ┌───────────────────────┐
│  First Part       │              │  Second Part          │
│  (Cached Base)    │              │  (Built Each Time)    │
├───────────────────┤              ├───────────────────────┤
│ FROM python:3.11  │              │ FROM <cached-image>   │
│ RUN apt-get...    │              │ COPY . .              │
│ WORKDIR /app      │              │ CMD ["python", ...]   │
│ COPY requirements │              └───────────────────────┘
│ RUN pip install   │                        │
└───────────────────┘                        │
         │                                   │
         ▼                                   │
   Cache exists? ──No──► Build & Cache       │
         │                     │             │
        Yes                    │             │
         │                     │             │
         ▼                     ▼             │
   ┌─────────────────────────────┐           │
   │   Cached Base Image         │◄──────────┘
   │   localhost/buildah-cache-  │
   │   helper/Containerfile:hash │
   └─────────────────────────────┘
                  │
                  ▼
         Build Second Part
                  │
                  ▼
   ┌─────────────────────────────┐
   │   Final Image               │
   │   myimage:latest            │
   └─────────────────────────────┘
```

## Best Practices

### Choosing the Split Point

Split your Containerfile where the "stable" layers end and "frequently changing" layers begin:

```dockerfile
# === STABLE LAYERS (cache these) ===
FROM python:3.11-slim

# System dependencies - rarely change
RUN apt-get update && apt-get install -y \
    gcc \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Python dependencies - change occasionally
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
# ^^^ SPLIT HERE (e.g., --split-at 12)

# === FREQUENTLY CHANGING LAYERS ===
# Application code - changes often
COPY . .

EXPOSE 8000
CMD ["python", "app.py"]
```

### Tips

1. **Split after dependency installation** - Dependencies change less often than application code

2. **Keep the split point stable** - Changing the split line invalidates the cache

3. **Use `--dry-run` first** - Verify the split looks correct before building

4. **Custom cache tags for CI** - Use `--cache-tag` to share cache across builds:
   ```bash
   ./buildah_cache_helper.py --split-at 15 \
       --cache-tag registry.example.com/cache/myapp:deps \
       -t myapp:latest .
   ```

5. **Force rebuild when needed** - Use `--force-rebuild` after updating base image or dependencies

## Example: Multi-stage Build

For multi-stage builds, split within each stage or at stage boundaries:

```dockerfile
# Build stage
FROM node:18 AS builder
WORKDIR /build
COPY package*.json ./
RUN npm ci
# ^^^ Split here for build stage caching
COPY . .
RUN npm run build

# Production stage
FROM nginx:alpine
COPY --from=builder /build/dist /usr/share/nginx/html
```

## Managing Cache

### View cached images

```bash
buildah images | grep buildah-cache-helper
```

### Remove all cached images

```bash
buildah images --format '{{.Name}}:{{.Tag}}' | \
    grep buildah-cache-helper | \
    xargs -r buildah rmi
```

### Remove specific cache

```bash
buildah rmi localhost/buildah-cache-helper/Containerfile:a1b2c3d4
```

## Development

### Running Tests

```bash
# Install dev dependencies
pip install -e ".[dev]"

# Run all tests
python3 -m pytest tests/ -v

# Run with coverage
python3 -m pytest tests/ --cov=. --cov-report=term-missing

# Run specific test file
python3 -m pytest tests/test_integration.py -v
```

### Test Structure

```
tests/
├── conftest.py                      # Shared fixtures
├── test_containerfile_splitter.py   # Containerfile parsing tests
├── test_buildah_bud_parser.py       # Argument parsing tests
├── test_buildah_helper.py           # Buildah interaction tests
└── test_integration.py              # End-to-end workflow tests
```

## License

MIT
