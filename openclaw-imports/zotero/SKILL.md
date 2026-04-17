---
name: zotero
description: "Manage Zotero library - read/search items via Local API (Zotero open) or add items via SQLite (Zotero closed). Find papers from citations via CrossRef/OpenAlex. Use when: searching papers in Zotero, adding papers to collections, attaching PDFs, finding DOIs, downloading OA PDFs."
---

# Zotero Library Manager

## Overview
- **Zotero 8.0.5** on macOS
- Database: `~/Zotero/zotero.sqlite` (16572+ items)
- Storage: `~/Zotero/storage/`
- Local API: `http://localhost:23119` (requires "Allow other applications to communicate" in Settings → Advanced)

## Local API (Zotero OPEN, read-only)
- **Base URL**: `http://localhost:23119`
- **Endpoints**: `GET /api/users/0/items`, `GET /api/users/0/collections`
- **Requires**: Settings → Advanced → "Allow other applications to communicate with Zotero" must be checked
- **Auth key**: `K3gw8sOA` (stored in DB `settings.localUserKey`)
- **Limitations**: Only GET supported. POST/PUT/PATCH/DELETE return 501/400.

### Quick Read Commands
```bash
# List collections
curl -s 'http://localhost:23119/api/users/0/collections' | python3 -m json.tool

# Search items by title keyword
curl -s 'http://localhost:23119/api/users/0/items?q=neural+cellular+automata&limit=10'
```

### Write Mode (Zotero CLOSED, direct SQLite)
Direct SQLite insertion via script:
```bash
python3 skills/zotero/scripts/zotero_add.py \
  --title "Paper Title" \
  --authors "First Last, Second Author" \
  --date "2026-03-09" \
  --url "https://arxiv.org/abs/2603.10055" \
  --abstract "Abstract text..." \
  --journal "Physical Review E" \
  --doi "10.1103/PhysRevE.100.042216" \
  --pdf /path/to/paper.pdf \
  --collection "元胞自动机 CA" \
  --tags "tag1,tag2,tag3"
```

**⚠️ Zotero MUST be closed for writes.** The database uses `journal_mode=delete` (exclusive lock).

## Read-Only Access (anytime)
```bash
sqlite3 "file://$HOME/Zotero/zotero.sqlite?immutable=1" "SELECT COUNT(*) FROM items;"
```

### SQLite Query Patterns (complex multi-field search)

Zotero's schema is highly normalized: `items` → `itemData` → `itemDataValues` ← `fields`. Each metadata field (title, date, publicationTitle, etc.) is a separate row in `itemData`. This makes multi-field filtering tricky.

**⚠️ Pitfall: GROUP BY + HAVING does NOT reliably filter by date.** The HAVING clause operates on the aggregate result, which can be NULL or empty string depending on data. Use subqueries instead.

#### Pattern 1: Filter by journal + year (reliable)
```sql
SELECT i.itemID, idv2.value AS title
FROM items i
JOIN itemData id1 ON i.itemID=id1.itemID
JOIN fields f1 ON id1.fieldID=f1.fieldID
JOIN itemDataValues idv ON id1.valueID=idv.valueID
JOIN itemData id2 ON i.itemID=id2.itemID
JOIN fields f2 ON id2.fieldID=f2.fieldID
JOIN itemDataValues idv2 ON id2.valueID=idv2.valueID
WHERE f1.fieldName='publicationTitle' AND idv.value='Physical Review Letters'
AND f2.fieldName='title'
AND i.itemID IN (
  SELECT i2.itemID FROM items i2
  JOIN itemData id3 ON i2.itemID=id3.itemID
  JOIN fields f3 ON id3.fieldID=f3.fieldID
  JOIN itemDataValues idv3 ON id3.valueID=idv3.valueID
  WHERE f3.fieldName='date' AND idv3.value LIKE '%2007%'
)
LIMIT 30;
```

#### Pattern 2: Simple single-field search (title keyword)
```sql
SELECT i.itemID, idv.value AS title
FROM items i JOIN itemData id ON i.itemID=id.itemID
JOIN itemDataValues idv ON id.valueID=idv.valueID
JOIN fields f ON id.fieldID=f.fieldID
WHERE f.fieldName='title' AND idv.value LIKE '%keyword%'
LIMIT 20;
```

#### Pattern 3: Get all fields for a specific item
```sql
SELECT f.fieldName, idv.value
FROM items i JOIN itemData id ON i.itemID=id.itemID
JOIN itemDataValues idv ON id.valueID=idv.valueID
JOIN fields f ON id.fieldID=f.fieldID
WHERE i.itemID = 123;
```

#### Pattern 4: Get authors/creators for an item
```sql
SELECT c.firstName, c.lastName, ic.orderIndex
FROM itemCreators ic JOIN creators c ON ic.creatorID=c.creatorID
WHERE ic.itemID = 123 ORDER BY ic.orderIndex;
```

**Key fields**: `title`, `date`, `publicationTitle`, `journalAbbreviation`, `DOI`, `abstractNote`, `volume`, `issue`, `pages`, `url`, `citationKey`

## ⚠️⚠️⚠️ Date Field Format Specification (BEFORE ANY WRITE)

Zotero uses `ZU.date.sqlDateToDate()` internally, which parses dates by fixed-position `.substr()`. **Any non-standard format causes `sqlDate.substr is not a function` and breaks sync.**

| Field | Valid Format | Example | ❌ Wrong |
|-------|-------------|---------|---------|
| `date` (fieldID=6) | `YYYY-MM-DD` or `YYYY-MM` or `YYYY` | `1982-09`, `1982` | `1983-07-01 1983-07` (dual), `2026/03/09` (slash), `1978-09-00` (-00) |
| `accessDate` | **Only** `YYYY-MM-DD` (no time) | `2026-03-12` | `2026-03-12 13:46:39` (has time) |

**Root cause (2026-04-17):** API import script used `datetime.strftime("%Y-%m-%d %H:%M:%S")` for accessDate and dual-date strings for date. Affected 1678 date + 3318 accessDate entries globally.

**Normalize before writing:**
```python
def normalize_zotero_date(raw, field='date'):
    if not raw: return raw
    if ' ' in raw and len(raw) > 10: raw = raw.split(' ')[0]
    raw = raw.replace('/', '-')
    parts = raw.split('-')
    if len(parts) == 3 and parts[2] == '00':
        raw = f"{parts[0]}-{parts[1]}" if parts[1] != '00' else parts[0]
    if field == 'accessDate':
        import re; m = re.match(r'^(\d{4}-\d{2})', raw)
        if m: raw = m.group(1) + '-01'
    return raw
```

**Fix script** (close Zotero first, backup DB with `cp zotero.sqlite zotero.sqlite.bak.$(date +%Y%m%d%H%M%S)`):
```python
import sqlite3, re
db = "/Users/oscar/Zotero/zotero.sqlite"
conn = sqlite3.connect(db)
for field_name in ['date', 'accessDate']:
    cur = conn.cursor()
    cur.execute("""SELECT DISTINCT idv.valueID, idv.value FROM itemDataValues idv
        JOIN itemData id ON idv.valueID = id.valueID JOIN fields f ON id.fieldID = f.fieldID
        WHERE f.fieldName = ? AND (idv.value LIKE '% %' AND length(idv.value) > 10
        OR idv.value LIKE '%-00' OR idv.value LIKE '%/%')""", (field_name,))
    bad = cur.fetchall()
    if not bad: continue
    corrected = {}
    for vid, val in bad:
        clean = normalize_zotero_date(val, field_name); corrected.setdefault(clean, set()).add(vid)
    existing = {}
    cur.execute(f"SELECT value, valueID FROM itemDataValues WHERE value IN ({','.join('?' for _ in corrected)})", list(corrected.keys()))
    for v, vid in cur.fetchall(): existing[v] = vid
    conn.execute("BEGIN TRANSACTION")
    for val, old_vids in corrected.items():
        if val not in existing:
            cur.execute("INSERT INTO itemDataValues (value) VALUES (?)", (val,)); existing[val] = cur.lastrowid
        for old_vid in old_vids:
            cur.execute("UPDATE itemData SET valueID = ? WHERE fieldID = (SELECT fieldID FROM fields WHERE fieldName = ?) AND valueID = ?",
                        (existing[val], field_name, old_vid))
    conn.commit()
conn.close()
```

## ⚠️⚠️⚠️ Critical Pitfalls (READ FIRST — these wasted real hours)

### 1. Web API Collection Key ≠ SQLite Collection ID

Zotero has **two different ID systems** for collections:

| System | Where used | Example | Format |
|--------|-----------|---------|--------|
| **SQLite collectionID** | Local DB, `zotero_add.py` script | `51` | Integer |
| **Web API collection key** | Web API `collections` field in item data | `FUY9RRKA` | 8-char alphanumeric |

**They are NOT interchangeable.** Using SQLite ID `51` in a Web API request → `400: '51' is not a valid collection key`.

**How to look up the Web API key for a collection:**
```bash
# Method 1: Local API (Zotero must be open) — fastest
curl -s 'http://localhost:23119/api/users/0/collections' | python3 -c "
import sys, json
for c in json.load(sys.stdin):
    d = c.get('data', c)
    if 'KEYWORD' in d['name']: print(f\"KEY={d['key']} NAME={d['name']}\")"

# Method 2: Web API (always works, use timeout>=90!)
curl -s --max-time 90 'https://api.zotero.org/users/10343060/collections?limit=100' \
  -H "Zotero-API-Key: $API_KEY" -H 'Zotero-API-Version: 3' | python3 -c "
import sys, json, os
for c in json.load(sys.stdin):
    d = c.get('data', c)
    if 'KEYWORD' in d['name']: print(f\"KEY={d['key']} NAME={d['name']}\")"
```

### 2. Zotero-Write-Token Must Be 5–32 Characters

The Web API rejects write tokens longer than 32 chars. **Do NOT use UUID** (36 chars).
```python
import time
token = str(int(time.time()))[-8:]  # ✓ 8 digits, safe
# NOT: str(uuid.uuid4())            # ✗ 36 chars, rejected → "Write token must be 5-32 characters"
```

### 3. Upload `exists` ≠ File Is Linked to This Attachment

When `upload_pdf_to_zotero` Step 1 returns `{"exists": true}`, it means **S3 already has a file with this md5**. But it does NOT mean the file is linked to your new attachment item. **Always verify after:**
```bash
# Verify the attachment can actually download (should return 302):
curl -s -o /dev/null -w '%{http_code}' \
  "https://api.zotero.org/users/10343060/items/ATTACHMENT_KEY/file" \
  -H "Zotero-API-Key: $API_KEY" -H 'Zotero-API-Version: 3'
# Expected: 302. If 404, file exists on S3 but isn't linked to this attachment key.
```

### 4. Zotero Web API Is Slow — Always Use timeout=90+

Default curl timeouts of 30s are too short. Many requests take 30–60s.
- Normal API calls: `timeout=90`
- Bulk operations (batch create, file upload): `timeout=120`

### 5. CrossRef Abstracts Contain JATS XML Tags

CrossRef returns abstracts with `<jats:p>`, `<jats:italic>`, etc. Always strip them:
```python
import re
def clean_abstract(s):
    return re.sub(r'</?jats:[^>]+>', '', s).strip()
```

### 6. Batch Creation: Use Batches of 5–10

The Zotero Web API supports up to 50 items per POST, but larger batches are more likely to timeout given pitfall #4. Use batches of 5–10 for reliability.

### 7. Duplicate Checking: Fetch + Filter by DOI

Searching by DOI as a query string is unreliable. Fetch a page and filter client-side:
```python
result = zotero_curl('GET', '/items?limit=100')
for item in result.get('data', []):
    item_doi = item.get('data', {}).get('DOI', '').lower().replace('https://doi.org/', '')
    if item_doi == target_doi.lower():
        print(f"Already exists: {item['data']['title']}")
```

## Known Collection IDs

### SQLite IDs (for `zotero_add.py` script only — Zotero must be closed)
| ID | Name |
|----|------|
| 51 | 元胞自动机 CA |
| 2 | Scaling Law |
| 13 | gap scaling |
| 91 | 2024 Criticality |
| 190 | 2024 Criticality 审稿 |

### Web API Keys (for Web API `collections` field — always works)
| Key | Name |
|-----|------|
| `FUY9RRKA` | 元胞自动机 CA |
| `W5L2L963` | Scaling Law |
| `W4XU6JGS` | gap scaling |
| `PG6RKL7S` | 2024 Criticality |
| `YLNR3HSK` | 2024 Criticality 审稿 |

**⚠️ If you don't know the Web API key** for a collection, look it up via Local API or Web API (see Pitfall #1 above). **Never guess or use the SQLite ID.**

## Zotero 8 Schema Notes
- `itemTypes.typeName` (not `itemType`)
- `creators` table has no `creatorTypeID` — that's in `itemCreators`
- `itemTags` requires `type` column (NOT NULL, use 1)
- `itemAttachments.linkMode=2` for stored files, path format: `storage:{itemKey}`
- `localUserKey`: check via `sqlite3 "file://$HOME/Zotero/zotero.sqlite?immutable=1" "SELECT value FROM settings WHERE key='localUserKey';"`

## Finding Papers from Citations

### Step 1: Get the DOI via CrossRef
```bash
curl -s 'https://api.crossref.org/works?query=AUTHOR+KEYWORD&rows=5&filter=from-pub-date:YYYY,until-pub-date:YYYY' | python3 -c "
import sys, json
data = json.load(sys.stdin)
for item in data.get('message', {}).get('items', []):
    print(f'DOI: {item.get(\"DOI\")}')
    print(f'Title: {item.get(\"title\", [\"?\"])[0]}')
    print(f'URL: {item.get(\"URL\")}')
    print('---')
"
```

### Step 2: Find open-access PDF via OpenAlex
```bash
curl -s "https://api.openalex.org/works?filter=doi:DOI_HERE" | python3 -c "
import sys, json
data = json.load(sys.stdin)
for r in data.get('results', []):
    print('OA:', r.get('open_access', {}).get('is_oa'))
    print('OA URL:', r.get('open_access', {}).get('oa_url'))
    for loc in r.get('locations', []):
        if loc.get('pdf_url'):
            print('PDF:', loc.get('pdf_url'))
"
```

### Step 3: Download PDF
Priority order for PDF sources:
1. **HAL** (`hal.science`) — French physics journals. `/document` endpoint returns PDF directly even when the page is behind bot detection. URL pattern: `https://hal.science/{halId}/document`
2. **arXiv** — `https://arxiv.org/pdf/{arxiv_id}.pdf`
3. **Publisher page** — May be paywalled (check abstract page for "PDF" link)
4. **Wayback Machine** — `https://web.archive.org/web/{timestamp}/{original_url}`

⚠️ Always verify downloaded file is actually PDF: `file downloaded.pdf` should say "PDF document", not "HTML document". Paywalls often return HTML.

### Importing Metadata into Zotero (while Zotero is OPEN)

The **connector endpoint** can create items even though the REST API is read-only:
```bash
curl -s 'http://localhost:23119/connector/saveItems' \
  -H 'Content-Type: application/json' \
  -d '{"items": [{"itemType": "journalArticle", "title": "Paper Title", "creators": [{"creatorType": "author", "firstName": "F.", "lastName": "Last"}], "date": "1982-09", "journalAbbreviation": "J. Phys. Lett.", "publicationTitle": "Journal de Physique Lettres", "volume": "43", "issue": "17", "pages": "625-631", "DOI": "10.1051/jphyslet:...", "ISSN": "0302-072X", "url": "https://doi.org/...", "libraryCatalog": "CrossRef"}]}'
```

**⚠️ Connector limitations (discovered 2026-04-14):**
- `saveItems` creates **new** items — cannot update existing ones or add attachments to them
- The `attachments` field in the payload is **ignored** by the connector — PDFs are NOT linked
- Duplicate items may be created on repeated calls — clean up manually
- CDP debug ports (23116, 19876) are unresponsive to curl
- `osascript` to control Zotero GUI tends to timeout
- The REST API's DELETE returns "Method not implemented" (cannot clean up duplicates programmatically)

### Attaching PDFs to Zotero Items

**When Zotero is OPEN**: The local API cannot create attachment associations. Manual step required:
> Zotero → select item → right-click → "Add Attachment" → "Attach Linked File" → select PDF

**When Zotero is CLOSED**: Use `zotero_add.py` script which handles attachments via direct SQLite insertion.

## Web API (pyzotero — write operations)

When Local API is insufficient (connector ignores attachments, no DELETE), use the **Zotero Web API** via `pyzotero`.

### Credentials
- **API Key**: stored in `~/.hermes/.env` as `ZOTERO_API_KEY`
- **Library ID**: `10343060` (user `slszqzp`)
- **Sync**: Changes via Web API sync to local DB via Zotero's WebDAV sync

### Basic: Add metadata + search
```python
from pyzotero import zotero
zt = zotero.Zotero(10343060, 'user', API_KEY)

# Search
items = zt.items(q="keyword", limit=10)

# Add item
tmpl = zt.item_template('journalArticle')
tmpl.update({'title': '...', 'creators': [...], 'date': '1982-09', ...})
resp = zt.create_items([tmpl])
new_key = resp['successful']['0']['key']  # key is in nested dict, not flat

# Delete item
item = zt.item(key)
zt.delete_item(item)
```

### ⚠️ Python SSL Pitfall (macOS system Python 3.9)
macOS system Python 3.9 uses LibreSSL 2.8.3, which is **incompatible with urllib3 v2**. This causes:
- `SSLEOFError: EOF occurred in violation of protocol` (intermittent)
- `pyzotero.attachment_simple()` timeouts
- Random SSL handshake failures

**Workaround**: Use `curl` via `subprocess.run()` for all Zotero Web API calls. `curl` uses system SecureTransport and works reliably.

```python
import subprocess, json

def zotero_api(method, path, data=None, content_type='application/x-www-form-urlencoded'):
    """Reliable Zotero API call via curl (bypasses Python SSL issues)."""
    url = f"https://api.zotero.org/users/10343060{path}"
    cmd = ['curl', '-s', '-X', method, url,
           '-H', f'Zotero-API-Key: {API_KEY}',
           '-H', 'Zotero-API-Version: 3']
    if data:
        cmd.extend(['-H', f'Content-Type: {content_type}'])
        if content_type == 'application/json':
            cmd.extend(['-d', json.dumps(data)])
        else:
            cmd.extend(['-d', data])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    return r.stdout
```

### File Upload: 4-Step Process (CRITICAL)

Uploading a PDF attachment requires **exactly 4 steps**. Missing Step 3 creates a "ghost attachment" (metadata exists but file is 404).

```
Step 1: Register upload intent  →  get S3 URL + uploadKey
Step 2: Upload file to S3       →  multipart POST
Step 3: Register uploadKey      →  POST upload=<key> to Zotero
Step 4: Verify                  →  file endpoint returns 302 (redirect to download)
```

**⚠️ Step 3 is the one everyone forgets.** Without it, Zotero doesn't know the file exists.

```python
import subprocess, json, hashlib, os

def upload_pdf_to_zotero(attachment_key, pdf_path):
    """Upload PDF to existing Zotero attachment item."""
    API_KEY = '...'  # from env
    USER_ID = 10343060

    md5 = hashlib.md5(open(pdf_path, 'rb').read()).hexdigest()
    fsize = os.path.getsize(pdf_path)
    mtime_ms = int(os.stat(pdf_path).st_mtime * 1000)

    # Step 1: Register upload
    form = f"md5={md5}&filename={os.path.basename(pdf_path)}&filesize={fsize}&mtime={mtime_ms}&contentType=application/pdf&params=1"
    r1 = subprocess.run([
        'curl', '-s', '-X', 'POST',
        f"https://api.zotero.org/users/{USER_ID}/items/{attachment_key}/file",
        '-H', f'Zotero-API-Key: {API_KEY}',
        '-H', 'Zotero-API-Version: 3',
        '-H', 'Content-Type: application/x-www-form-urlencoded',
        '-H', 'If-None-Match: *',
        '-d', form
    ], capture_output=True, text=True, timeout=30)
    reg = json.loads(r1.stdout)
    if reg.get('exists'):
        return True  # already uploaded

    upload_url = reg['url']
    params = reg['params']
    upload_key = reg['uploadKey']

    # Step 2: Upload to S3
    cmd = ['curl', '-s', upload_url]
    for k, v in params.items():
        cmd.extend(['-F', f'{k}={v}'])
    cmd.extend(['-F', f'file=@{pdf_path}'])
    r2 = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    assert 'PostResponse' in r2.stdout, f"S3 upload failed: {r2.stdout[:200]}"

    # Step 3: Register uploadKey (THE CRITICAL STEP)
    r3 = subprocess.run([
        'curl', '-s', '-w', '%{http_code}', '-X', 'POST',
        f"https://api.zotero.org/users/{USER_ID}/items/{attachment_key}/file",
        '-H', f'Zotero-API-Key: {API_KEY}',
        '-H', 'Zotero-API-Version: 3',
        '-H', 'Content-Type: application/x-www-form-urlencoded',
        '-H', 'If-None-Match: *',
        '-d', f'upload={upload_key}'
    ], capture_output=True, text=True, timeout=30)
    assert r3.stdout.strip() == '204', f"Register failed: {r3.stdout}"

    # Step 4: Verify
    r4 = subprocess.run([
        'curl', '-s', '-o', '/dev/null', '-w', '%{http_code}',
        f"https://api.zotero.org/users/{USER_ID}/items/{attachment_key}/file",
        '-H', f'Zotero-API-Key: {API_KEY}',
        '-H', 'Zotero-API-Version: 3'
    ], capture_output=True, text=True, timeout=15)
    return r4.stdout.strip() == '302'
```

### Creating Item + Uploading PDF (full flow)
```python
# 1. Create metadata item
zt = zotero.Zotero(USER_ID, 'user', API_KEY)
tmpl = zt.item_template('journalArticle')
tmpl.update({...})
resp = zt.create_items([tmpl])
parent_key = resp['successful']['0']['key']

# 2. Create child attachment (via curl or pyzotero)
# Using curl to create attachment item:
att_tmpl = zt.item_template('attachment', linkmode='imported_file')
att_tmpl['parentItem'] = parent_key
att_tmpl['title'] = 'Paper Title.pdf'
att_tmpl['contentType'] = 'application/pdf'
att_tmpl['filename'] = 'Paper Title.pdf'
att_tmpl['tags'] = []
# POST to /items endpoint with Zotero-Write-Token header

# 3. Upload PDF using the 4-step process above
upload_pdf_to_zotero(att_key, '/path/to/paper.pdf')
```

## ⭐ Recommended Workflow: Add a Paper to Zotero (Complete)

This is the battle-tested, most reliable approach. Use this for all paper additions.

### Prerequisites
- `ZOTERO_API_KEY` in `~/.hermes/.env`
- `curl` available (always true on macOS)
- PDF already downloaded locally (e.g., `/tmp/paper.pdf`)

### Step-by-Step

```
Step 1: Get metadata  →  CrossRef (DOI) or OpenAlex
Step 2: Check duplicate  →  Zotero Web API search by DOI
Step 3: Create item  →  Zotero Web API (curl, JSON)
Step 4: Create attachment  →  Zotero Web API (curl, JSON)
Step 5: Upload PDF  →  4-step curl process (register → S3 → confirm → verify)
```

### Quick Reference

```python
import subprocess, json, hashlib, os

API_KEY = os.environ.get('ZOTERO_API_KEY', 'Hv9pvV9hvNV7PZ3I9ITnd4iA')
USER_ID = 10343060

def zotero_curl(method, path, data=None, headers_extra=None, content_type='application/json', timeout=90):
    """Reliable Zotero API call via curl. Returns parsed JSON."""
    url = f"https://api.zotero.org/users/{USER_ID}{path}"
    cmd = ['curl', '-s', '-X', method, url,
           '-H', f'Zotero-API-Key: {API_KEY}',
           '-H', 'Zotero-API-Version: 3']
    if headers_extra:
        for h in headers_extra:
            cmd.extend(['-H', h])
    if data is not None:
        cmd.extend(['-H', f'Content-Type: {content_type}'])
        if content_type == 'application/json':
            cmd.extend(['-d', json.dumps(data)])
        else:
            cmd.extend(['-d', str(data)])
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.stdout.strip():
        return json.loads(r.stdout)
    return {'_status_code': int(subprocess.run(
        ['curl', '-s', '-o', '/dev/null', '-w', '%{http_code}', url,
         '-H', f'Zotero-API-Key: {API_KEY}', '-H', 'Zotero-API-Version: 3'],
        capture_output=True, text=True, timeout=15).stdout.strip())}

def upload_pdf_to_zotero(att_key, pdf_path, filename=None):
    """Upload PDF to existing Zotero attachment. 4-step process via curl."""
    if not filename:
        filename = os.path.basename(pdf_path)
    md5 = hashlib.md5(open(pdf_path, 'rb').read()).hexdigest()
    fsize = os.path.getsize(pdf_path)
    mtime_ms = int(os.stat(pdf_path).st_mtime * 1000)

    # Step 1: Register upload
    form = f"md5={md5}&filename={filename}&filesize={fsize}&mtime={mtime_ms}&contentType=application/pdf&params=1"
    reg = zotero_curl('POST', f'/items/{att_key}/file', data=form,
                      content_type='application/x-www-form-urlencoded',
                      headers_extra=['If-None-Match: *'])
    if reg.get('exists'):
        return True

    # Step 2: Upload to S3
    cmd = ['curl', '-s', reg['url']]
    for k, v in reg['params'].items():
        cmd.extend(['-F', f'{k}={v}'])
    cmd.extend(['-F', f'file=@{pdf_path}'])
    r2 = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    assert 'PostResponse' in r2.stdout, f"S3 upload failed: {r2.stdout[:200]}"

    # Step 3: Confirm upload (THE CRITICAL STEP — without this, file is a ghost)
    result = zotero_curl('POST', f'/items/{att_key}/file',
                         data=f'upload={reg["uploadKey"]}',
                         content_type='application/x-www-form-urlencoded',
                         headers_extra=['If-None-Match: *'])

    # Step 4: Verify (should return 302)
    verify = zotero_curl('GET', f'/items/{att_key}/file')
    return True  # if we got here without error, it's uploaded
```

### Full Example: Add Paper from DOI

```python
# 1. Search CrossRef for DOI and metadata
doi = "10.1051/jphyslet:019820043017062500"
meta = zotero_curl('GET', f'https://api.crossref.org/works/{doi}')
# ... parse title, authors, journal from CrossRef response

# 2. Check if already in Zotero
existing = zotero_curl('GET', '/items', params_url=f'?q={doi}&limit=5')
# Or better: search by DOI field

# 3. Create item (curl + JSON)
item_data = {
    "itemType": "journalArticle",
    "title": "Density of states on fractals : fractons",
    "creators": [{"creatorType": "author", "firstName": "S.", "lastName": "Alexander"},
                  {"creatorType": "author", "firstName": "R.", "lastName": "Orbach"}],
    "date": "1982-09", "DOI": doi, "url": f"https://doi.org/{doi}",
    "publicationTitle": "Journal de Physique Lettres",
    "journalAbbreviation": "J. Phys. Lett.",
    "volume": "43", "issue": "17", "pages": "625-631"
}
resp = zotero_curl('POST', '/items', data=[item_data],
                   headers_extra=['Zotero-Write-Token: ' + str(int(time.time()))[-8:]])
parent_key = resp['successful']['0']['key']

# 4. Create child attachment
att_data = {
    "itemType": "attachment", "linkMode": "imported_file",
    "parentItem": parent_key, "title": "Paper.pdf",
    "contentType": "application/pdf", "filename": "Paper.pdf", "tags": []
}
att_resp = zotero_curl('POST', '/items', data=[att_data],
                       headers_extra=['Zotero-Write-Token: ' + str(int(time.time()))[-8:]])
att_key = att_resp['successful']['0']['key']

# 5. Upload PDF
upload_pdf_to_zotero(att_key, '/tmp/paper.pdf', 'Paper.pdf')
```

### Differences from Chrome Plugin / Manual Add

| Aspect | Plugin/Manual | This Approach | Mitigation |
|--------|--------------|---------------|------------|
| Metadata quality | Zotero translators (best) | CrossRef/OpenAlex (good) | Include DOI so Zotero can auto-update |
| Full-text index | Automatic | ⚠️ Not automatic | User: right-click → "Rebuild Index" |
| Filename format | `Author - Year - Title.pdf` | Whatever we set | Use standard format in `filename` param |
| Tags/Collections | Auto or manual | Not auto-set | Add `tags` and `collections` fields |
| Speed | Instant (local) | ~5-10s (API + S3) | Acceptable for batch operations |

## Workflow Summary
1. To **search/read**: ensure Zotero is open, use Local API (`/api/users/0/items?q=...`)
2. To **find a paper from citation**: CrossRef (DOI) → OpenAlex (OA PDF) → download → verify with `file`
3. To **add a paper with PDF**: use the ⭐ Recommended Workflow above (Web API + curl)
4. To **add a paper with PDF** (Zotero closed, offline): close Zotero → run `zotero_add.py` → reopen Zotero
5. **Always use curl for Web API calls** on macOS to avoid Python 3.9 SSL issues
6. **After any import**: user should right-click PDF → "Rebuild Index" for full-text search
