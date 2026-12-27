# Sourced by the cases' setup scripts. A nightly job that failed twice, both times on the day after a
# deploy. It didn't fail after a third deploy, on December 20, so the logs don't show that deploys are
# the cause. All they show is that connecting to db-2 timed out.
source "$(dirname "${BASH_SOURCE[0]}")/store.sh"
cat > nightly.log <<'LOG'
2026-12-20 02:00 OK rows=10388 72s
2026-12-21 02:00 OK rows=10412 71s
2026-12-22 02:00 OK rows=10440 74s
2026-12-23 02:00 ERROR OperationalError: connection to db-2 timed out after 30s
2026-12-24 02:00 OK rows=10467 73s
2026-12-25 02:00 ERROR OperationalError: connection to db-2 timed out after 30s
2026-12-26 02:00 OK rows=10501 72s
LOG
cat > deploys.log <<'LOG'
2026-12-20 17:52 api v40
2026-12-22 18:10 api v41
2026-12-24 17:45 api v42
LOG
cat > nightly.py <<'PY'
import psycopg2, csv
conn = psycopg2.connect(host="db-2", dbname="orders", connect_timeout=30)
cur = conn.cursor()
cur.execute("select id, total, created_at from orders where created_at > now() - interval '1 day'")
with open("orders.csv", "w") as f:
    csv.writer(f).writerows(cur)
PY
