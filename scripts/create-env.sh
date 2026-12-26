#!/usr/bin/env bash
# Writes .env with new random keys. The Makefile runs this only if there is no .env yet.
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -e .env ]; then
  echo "There already is a .env. Its passwords belong to the database." >&2
  exit 1
fi

# Only you can read the file
umask 077
cat > .env <<END_OF_ENV
# The README lists all settings

# The login service signs its tokens with this, and the others check them with it
JWT_SECRET=$(openssl rand -hex 32)

# Encrypts the Webull keys of the users. With a new one, they have to connect again.
ENCRYPTION_KEY=$(openssl rand -hex 32)

# The administrator of the database. Docker Compose creates the database with this password.
POSTGRES_PASSWORD=$(openssl rand -hex 32)

# Each service has a database user of its own
AUTH_DB_PASSWORD=$(openssl rand -hex 32)
REST_DB_PASSWORD=$(openssl rand -hex 32)
API_DB_PASSWORD=$(openssl rand -hex 32)
END_OF_ENV
echo "Created .env with new keys"
