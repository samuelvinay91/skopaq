-- Create separate database for Cognee (avoids table name collisions with Langfuse)
SELECT 'CREATE DATABASE cognee OWNER skopaq'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'cognee')\gexec

-- Enable pgvector in cognee database
\c cognee
CREATE EXTENSION IF NOT EXISTS vector;
