#!/bin/bash
set -e  # stop immediately if any command fails

echo "Creating NexusDesk production folder structure..."

# App package
mkdir -p app/db
mkdir -p app/services
mkdir -p app/routes

# __init__.py files — these mark each folder as a Python package
touch app/__init__.py
touch app/db/__init__.py
touch app/services/__init__.py
touch app/routes/__init__.py

# App-level files (empty for now, we'll fill them in step by step)
touch app/main.py
touch app/config.py
touch app/models.py

# db layer
touch app/db/models.py
touch app/db/session.py

# services layer
touch app/services/auth.py
touch app/services/tenants.py
touch app/services/memory.py
touch app/services/retrieval.py
touch app/services/tools.py
touch app/services/escalations.py

# routes layer
touch app/routes/chat.py
touch app/routes/documents.py
touch app/routes/health.py

# scripts folder for one-off setup/maintenance scripts
mkdir -p scripts

echo "Skeleton created. Structure:"
find app scripts -type f | sort