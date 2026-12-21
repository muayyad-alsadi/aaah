# Aaah Website — Task Runner
# Run `just` to list all available recipes.

set shell := ["bash", "-euo", "pipefail", "-c"]

# List available recipes
default:
    @just --list

# Install Node dependencies and verify Hugo modules
install:
    npm install
    hugo mod get ./...

# Generate theme CSS from data/theme.json
theme:
    node scripts/themeGenerator.js

# Start local development server with live reload
dev: theme
    @test -f hugo_stats.json || hugo --gc --quiet
    npx concurrently "node scripts/themeGenerator.js --watch" "hugo server --disableFastRender --navigateToChanged"

# Build the static production website into public/
build: theme
    hugo --gc --minify --forceSyncStatic

# Build and check that no known trackers or analytics scripts are in public/
check: build
    @echo "Checking built output for trackers..."
    @if grep -rnE "google-analytics|googletagmanager|gtag\(|adsbygoogle|open-remark|matomo|plausible|crisp\.chat" public/; then \
        echo "ERROR: Tracker reference found in public/!" >&2; \
        exit 1; \
    fi
    @echo "OK: No trackers found in public/."

# Format project files with Prettier
fmt:
    npx prettier -w .

# Remove generated build artifacts
clean:
    rm -rf public resources hugo_stats.json .hugo_build.lock themes/hugoplate/assets/css/generated-theme.css

# Update Hugo modules
update-modules:
    node scripts/clearModules.js
    hugo mod clean --all
    hugo mod get -u ./...
    hugo mod tidy
