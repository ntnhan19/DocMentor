#!/usr/bin/env bash
set -o errexit

echo "🔄 Starting Render production build..."

echo "📦 Installing Python dependencies..."
pip install --upgrade pip
pip install -r requirements.txt

echo "📁 Creating runtime directories..."
mkdir -p uploads exports

echo "🗄️ Running database migrations (safe incremental upgrade)..."
alembic upgrade head

echo "✅ Build completed successfully!"
