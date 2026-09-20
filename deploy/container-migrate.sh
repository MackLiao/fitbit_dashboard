#!/bin/sh
# This service is intentionally profile-gated. Ordinary application startup
# never applies migrations or creates seed data.
set -eu
exec alembic upgrade head
