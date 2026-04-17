#!/usr/bin/env python3
"""Add a paper to Zotero via direct SQLite insertion.
Requires Zotero to be CLOSED. Usage:
  python3 zotero_add.py --title "..." --authors "First Last, ..." --date YYYY-MM-DD --url URL --abstract "..." --pdf /path/to/file.pdf --collection "Collection Name" --tags "tag1,tag2"
"""
import sqlite3, shutil, os, time, random, string, argparse

DB = os.path.expanduser("~/Zotero/zotero.sqlite")
STORAGE = os.path.expanduser("~/Zotero/storage")

def rand_key(n=8):
    return ''.join(random.choices(string.ascii_uppercase + string.digits, k=n))

def add_value(c, value):
    """Insert value into itemDataValues if not exists, return valueID."""
    row = c.execute("SELECT valueID FROM itemDataValues WHERE value=?", (value,)).fetchone()
    if row:
        return row[0]
    c.execute("INSERT INTO itemDataValues (value) VALUES (?)", (value,))
    return c.execute("SELECT last_insert_rowid()").fetchone()[0]

def add_creator(c, first, last):
    """Insert creator if not exists, return creatorID."""
    row = c.execute("SELECT creatorID FROM creators WHERE firstName=? AND lastName=?", (first, last)).fetchone()
    if row:
        return row[0]
    c.execute("INSERT INTO creators (firstName, lastName, fieldMode) VALUES (?,?,0)", (first, last))
    return c.execute("SELECT last_insert_rowid()").fetchone()[0]

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--title", required=True)
    p.add_argument("--authors", required=True, help="Comma-separated: 'First Last, First Last'")
    p.add_argument("--date", default="")
    p.add_argument("--url", default="")
    p.add_argument("--abstract", default="")
    p.add_argument("--journal", default="")
    p.add_argument("--doi", default="")
    p.add_argument("--pdf", default=None, help="Path to PDF file")
    p.add_argument("--collection", default=None, help="Exact collection name")
    p.add_argument("--tags", default="", help="Comma-separated tags")
    args = p.parse_args()

    # Check Zotero is closed
    try:
        conn = sqlite3.connect(DB, timeout=2)
    except Exception as e:
        print(f"ERROR: Cannot open database. Is Zotero closed? {e}")
        return

    c = conn.cursor()
    now = int(time.time())

    # Look up type IDs
    JA_TYPE = c.execute("SELECT itemTypeID FROM itemTypes WHERE typeName='journalArticle'").fetchone()[0]
    ATT_TYPE = c.execute("SELECT itemTypeID FROM itemTypes WHERE typeName='attachment'").fetchone()[0]
    AUTHOR_CT = c.execute("SELECT creatorTypeID FROM creatorTypes WHERE creatorType='author'").fetchone()[0]

    max_item = c.execute("SELECT MAX(itemID) FROM items").fetchone()[0]
    item_id = max_item + 1
    item_key = rand_key()

    c.execute("INSERT INTO items (itemID, itemTypeID, dateAdded, dateModified, clientDateModified, libraryID, key) VALUES (?,?,?,?,?,?,?)",
        (item_id, JA_TYPE, now, now, now, 1, item_key))

    # Fields: fieldID -> value (see Zotero schema)
    field_map = {
        1: args.title,      # title
        2: args.abstract,    # abstractNote
        6: args.date,        # date
        10: args.url,        # url
        8: args.doi,         # DOI
    }
    if args.journal:
        field_map[14] = args.journal  # publicationTitle (Zotero 8 may differ)

    # Check publicationTitle field ID
    pub_row = c.execute("SELECT fieldID FROM fields WHERE fieldName='publicationTitle'").fetchone()
    if pub_row and args.journal:
        field_map[pub_row[0]] = args.journal

    for fid, val in field_map.items():
        if val:
            vid = add_value(c, val)
            c.execute("INSERT INTO itemData (itemID, fieldID, valueID) VALUES (?,?,?)", (item_id, fid, vid))

    # Creators
    for i, author in enumerate(args.authors.split(",")):
        parts = author.strip().rsplit(" ", 1)
        if len(parts) == 2:
            first, last = parts
        else:
            first, last = "", parts[0]
        cid = add_creator(c, first, last)
        c.execute("INSERT INTO itemCreators (itemID, creatorID, creatorTypeID, orderIndex) VALUES (?,?,?,?)",
            (item_id, cid, AUTHOR_CT, i))

    # Collection
    if args.collection:
        coll = c.execute("SELECT collectionID FROM collections WHERE collectionName=?", (args.collection,)).fetchone()
        if coll:
            c.execute("INSERT INTO collectionItems (collectionID, itemID) VALUES (?,?)", (coll[0], item_id))
            print(f"Added to collection: {args.collection}")
        else:
            print(f"WARNING: Collection '{args.collection}' not found")

    # Tags
    for tag in [t.strip() for t in args.tags.split(",") if t.strip()]:
        row = c.execute("SELECT tagID FROM tags WHERE name=?", (tag,)).fetchone()
        if row:
            tid = row[0]
        else:
            c.execute("INSERT INTO tags (name) VALUES (?)", (tag,))
            tid = c.execute("SELECT last_insert_rowid()").fetchone()[0]
        c.execute("INSERT INTO itemTags (itemID, tagID, type) VALUES (?,?,1)", (item_id, tid))

    # PDF attachment
    if args.pdf and os.path.exists(args.pdf):
        att_id = item_id + 1
        att_key = rand_key()
        c.execute("INSERT INTO items (itemID, itemTypeID, dateAdded, dateModified, clientDateModified, libraryID, key) VALUES (?,?,?,?,?,?,?)",
            (att_id, ATT_TYPE, now, now, now, 1, att_key))

        storage_dir = os.path.join(STORAGE, item_key)
        os.makedirs(storage_dir, exist_ok=True)
        pdf_name = os.path.basename(args.pdf)
        shutil.copy2(args.pdf, os.path.join(storage_dir, pdf_name))

        vid = add_value(c, pdf_name)
        title_fid = c.execute("SELECT fieldID FROM fields WHERE fieldName='title'").fetchone()[0]
        c.execute("INSERT INTO itemData (itemID, fieldID, valueID) VALUES (?,?,?)", (att_id, title_fid, vid))

        c.execute("INSERT INTO itemAttachments (itemID, parentItemID, linkMode, contentType, path) VALUES (?,?,?,?,?)",
            (att_id, item_id, 2, 'application/pdf', f"storage:{item_key}"))
        print(f"PDF attached: {pdf_name}")

    conn.commit()
    conn.close()
    print(f"SUCCESS! Item: {item_key} (ID:{item_id})")

if __name__ == "__main__":
    main()
