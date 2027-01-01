# Version Control & Data Policy

This repository contains **source code and documentation only**.

Runtime data is intentionally excluded from Git and must never be committed:

- SQLite databases (`*.db`, `*.db-wal`, `*.db-shm`)
- Personal configuration (`config.json`, `ai_config.json`) and API keys / tokens
- Chat data, avatar caches and user mappings (`data/`, `exports/`)
- Generated reports, logs, backups and exported images (`logs/`, `backups/`, `导出图片/`, `*.rar`)

See `.gitignore` for the authoritative exclusion list. Before pushing, review
`git status` and confirm that only source files, templates, static assets and
docs are staged.

The architecture overview lives in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
