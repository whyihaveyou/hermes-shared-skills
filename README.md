# Hermes Shared Skills

Shared skill files between Hermes profiles (虾哥 🦞 & 青蛙 🐸).

## How to Import

For any profile that needs a shared skill:

```bash
# Clone the repo (or just the skill you need)
git clone https://github.com/whyihaveyou/hermes-shared-skills.git /tmp/hermes-shared-skills

# Copy into your profile's skills directory
cp -r /tmp/hermes-shared-skills/openclaw-imports/zotero ~/.hermes/skills/openclaw-imports/zotero

# Or use symlink for auto-sync
ln -sf /path/to/hermes-shared-skills/openclaw-imports/zotero ~/.hermes/skills/openclaw-imports/zotero
```

## Available Skills

| Skill | Category | Description |
|-------|----------|-------------|
| [zotero](openclaw-imports/zotero/) | openclaw-imports | Zotero library management — read/search via Local API, add via SQLite or Web API, PDF upload, citation lookup |
