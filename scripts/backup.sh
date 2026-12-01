#!/bin/bash
set -e

# Resolve the project root directory where docker-compose.yml is located
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# Define the local host backups directory
BACKUP_DIR="$PROJECT_ROOT/backups"

# Ensure host backups directory exists
mkdir -p "$BACKUP_DIR"

# Generate backup filename with timestamp
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
BACKUP_FILE="$BACKUP_DIR/backup_$TIMESTAMP.sql"

echo "Starting database backup..."

# Load environment variables from .env if it exists
if [ -f "$PROJECT_ROOT/.env" ]; then
    # Filter out comments and empty lines, and export variables
    while IFS= read -r line || [ -n "$line" ]; do
        # Ignore comments and empty lines
        if [[ ! "$line" =~ ^# ]] && [[ ! -z "$line" ]]; then
            export "$line"
        fi
    done < "$PROJECT_ROOT/.env"
fi

DB_USER=${POSTGRES_USER:-user}
DB_NAME=${POSTGRES_DB:-nomina_bot}
DB_PASSWORD=${POSTGRES_PASSWORD:-pass}

# Run pg_dump inside the container and output to host file
# We use docker compose exec -T to disable TTY
docker compose -f "$PROJECT_ROOT/docker-compose.yml" exec -T db sh -c "PGPASSWORD='$DB_PASSWORD' pg_dump -U '$DB_USER' -d '$DB_NAME'" > "$BACKUP_FILE"

# Check if backup file was created and is non-empty
if [ -s "$BACKUP_FILE" ]; then
    echo "Backup completed successfully: $BACKUP_FILE"
else
    echo "Error: Backup file is empty or was not created."
    rm -f "$BACKUP_FILE"
    exit 1
fi

# Prune backups older than 7 days
echo "Pruning backups older than 7 days..."
find "$BACKUP_DIR" -name "backup_*.sql" -type f -mtime +7 -delete

echo "Backup rotation complete."
