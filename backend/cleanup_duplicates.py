"""
cleanup_duplicates.py
---------------------
One-time script to remove duplicate email accounts from recon_data.db.
Run once from the backend/ folder:
    python cleanup_duplicates.py

Keeps the OLDEST account (lowest id) for each duplicate email.
Soft-deletes the newer duplicates so their run history is preserved.
"""
import sqlite3
from pathlib import Path
from datetime import datetime

DB = Path(__file__).parent / "recon_data.db"

def run():
    con = sqlite3.connect(str(DB))
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")

    # Find all emails with more than one account
    dupes = con.execute("""
        SELECT email, COUNT(*) as cnt, MIN(id) as keep_id
        FROM users
        WHERE deleted_at IS NULL
        GROUP BY LOWER(email)
        HAVING cnt > 1
    """).fetchall()

    if not dupes:
        print("No duplicate emails found. Database is clean.")
        con.close()
        return

    now = datetime.now().isoformat()
    total_removed = 0

    for row in dupes:
        email = row["email"]
        keep_id = row["keep_id"]
        # Get all duplicate ids to soft-delete (all except keep_id)
        victims = con.execute(
            "SELECT id, name, role FROM users WHERE LOWER(email)=LOWER(?) AND id!=?",
            (email, keep_id)
        ).fetchall()

        for v in victims:
            if v["role"] == "super_admin":
                print(f"  SKIP  id={v['id']} {email} (super_admin — won't touch)")
                continue
            anon_email = f"deleted_{v['id']}@removed.finrecon"
            con.execute("""
                UPDATE users
                SET name='[Deleted Duplicate]', email=?, is_active=0,
                    deleted_at=?, deleted_by=NULL
                WHERE id=?
            """, (anon_email, now, v["id"]))
            # Kill their sessions
            con.execute("DELETE FROM sessions WHERE user_id=?", (v["id"],))
            print(f"  REMOVED  id={v['id']} '{v['name']}' <{email}> role={v['role']}")
            total_removed += 1

        keep = con.execute("SELECT name, role FROM users WHERE id=?", (keep_id,)).fetchone()
        print(f"  KEPT     id={keep_id} '{keep['name']}' <{email}> role={keep['role']}")

    con.commit()
    con.close()
    print(f"\nDone. {total_removed} duplicate account(s) removed.")

if __name__ == "__main__":
    run()
