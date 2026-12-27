"""Reproducible, local-only analysis for the Zippto Night Owl case.

Uses only the Python standard library for data work and sqlite3 for analysis.
Raw input files are read only; all derived artifacts are written under outputs/.

Run with:
    python run_analysis.py
"""
from __future__ import annotations

import csv
import html
import json
import math
import sqlite3
import statistics
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parent
OUT = ROOT / "outputs"
DB_PATH = OUT / "night_owl_analysis.sqlite"
LAUNCH_TS = "2026-09-28 00:00:00"
LAUNCH_DATE = date(2026, 9, 28)
IST = timezone(timedelta(hours=5, minutes=30))
CITY_MAP = {
    "bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru",
    "mumbai": "Mumbai", "bombay": "Mumbai",
    "gurugram": "Gurugram", "gurgaon": "Gurugram",
    "hyderabad": "Hyderabad", "hyd": "Hyderabad",
}
CITY_ORDER = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]
HOUR_BANDS = [
    ("Night (00:00–03:59)", 0, 3, 1),
    ("Early (04:00–07:59)", 4, 7, 2),
    ("Morning (08:00–11:59)", 8, 11, 3),
    ("Afternoon (12:00–15:59)", 12, 15, 4),
    ("Evening (16:00–19:59)", 16, 19, 5),
    ("Late (20:00–23:59)", 20, 23, 6),
]


def canon_city(value: str) -> str:
    key = value.strip().lower()
    if key not in CITY_MAP:
        raise ValueError(f"Unmapped city value: {value!r}")
    return CITY_MAP[key]


def parse_ist(value: str) -> tuple[datetime, int]:
    """Return local IST naive datetime and a flag that the source was UTC-stamped."""
    if value.endswith("Z"):
        utc_dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return utc_dt.astimezone(IST).replace(tzinfo=None), 1
    return datetime.fromisoformat(value), 0


def hour_band(hour: int) -> tuple[str, int]:
    for label, start, end, sort in HOUR_BANDS:
        if start <= hour <= end:
            return label, sort
    raise ValueError(f"Invalid hour: {hour}")


def fmt_inr(value: float | None, decimals: int = 0) -> str:
    if value is None:
        return "—"
    return f"₹{value:,.{decimals}f}"


def fmt_num(value: float | int | None, decimals: int = 0) -> str:
    if value is None:
        return "—"
    return f"{value:,.{decimals}f}"


def fmt_pct(value: float | None, decimals: int = 1) -> str:
    if value is None:
        return "—"
    return f"{100 * value:,.{decimals}f}%"


def fmt_p(value: float) -> str:
    """Format p-values without falsely reporting an underflow as an exact zero."""
    return "<1e-300" if value == 0.0 else f"{value:.4g}"


def sql_rows(con: sqlite3.Connection, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
    return con.execute(sql, params).fetchall()


def scalar(con: sqlite3.Connection, sql: str):
    return con.execute(sql).fetchone()[0]


def table_md(headers: list[str], rows: list[list[object]]) -> str:
    def cell(v: object) -> str:
        return str(v).replace("|", "\\|").replace("\n", "<br>")
    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join(["---"] * len(headers)) + " |"]
    lines.extend("| " + " | ".join(cell(v) for v in row) + " |" for row in rows)
    return "\n".join(lines)


def normal_p(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2))


def mean_test(a: list[float], b: list[float]) -> dict[str, float]:
    """Large-sample Welch comparison: a minus b, 95% normal CI."""
    n_a, n_b = len(a), len(b)
    ma, mb = statistics.fmean(a), statistics.fmean(b)
    va = statistics.variance(a) if n_a > 1 else 0.0
    vb = statistics.variance(b) if n_b > 1 else 0.0
    se = math.sqrt(va / n_a + vb / n_b)
    diff = ma - mb
    z = diff / se if se else 0.0
    return {
        "a": ma, "b": mb, "diff": diff, "se": se,
        "lo": diff - 1.96 * se, "hi": diff + 1.96 * se,
        "p": normal_p(z) if se else 1.0,
    }


def ratio_test(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> dict[str, float]:
    """Difference of ratios of user totals (y/x), with a cluster-at-user delta CI."""
    def group(v: list[tuple[float, float]]) -> tuple[float, float]:
        n = len(v)
        my = statistics.fmean(x[0] for x in v)
        mx = statistics.fmean(x[1] for x in v)
        ratio = my / mx if mx else float("nan")
        residuals = [y - ratio * x for y, x in v]
        var = statistics.variance(residuals) / (n * mx * mx) if n > 1 and mx else float("nan")
        return ratio, var
    ra, va = group(a)
    rb, vb = group(b)
    se = math.sqrt(va + vb)
    diff = ra - rb
    z = diff / se if se else 0.0
    return {
        "a": ra, "b": rb, "diff": diff, "se": se,
        "lo": diff - 1.96 * se, "hi": diff + 1.96 * se,
        "p": normal_p(z) if se else 1.0,
    }


def gammaincc(a: float, x: float) -> float:
    """Regularized upper incomplete gamma; sufficient for chi-square p-values."""
    if x < 0 or a <= 0:
        return float("nan")
    if x == 0:
        return 1.0
    gln = math.lgamma(a)
    if x < a + 1:
        ap = a
        summ = 1.0 / a
        delta = summ
        for _ in range(1000):
            ap += 1.0
            delta *= x / ap
            summ += delta
            if abs(delta) < abs(summ) * 3e-14:
                break
        return max(0.0, min(1.0, 1.0 - summ * math.exp(-x + a * math.log(x) - gln)))
    b = x + 1.0 - a
    c = 1.0 / 1e-300
    d = 1.0 / b
    h = d
    for i in range(1, 1000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        if abs(d) < 1e-300:
            d = 1e-300
        c = b + an / c
        if abs(c) < 1e-300:
            c = 1e-300
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 3e-14:
            break
    return max(0.0, min(1.0, math.exp(-x + a * math.log(x) - gln) * h))


def chi_square_p(table: list[list[int]]) -> tuple[float, int, float]:
    row_totals = [sum(r) for r in table]
    col_totals = [sum(row[j] for row in table) for j in range(len(table[0]))]
    total = sum(row_totals)
    chi = 0.0
    for i, row in enumerate(table):
        for j, observed in enumerate(row):
            expected = row_totals[i] * col_totals[j] / total
            chi += (observed - expected) ** 2 / expected
    df = (len(table) - 1) * (len(table[0]) - 1)
    return chi, df, gammaincc(df / 2, chi / 2)


def create_schema(con: sqlite3.Connection) -> None:
    con.executescript("""
    PRAGMA foreign_keys = ON;
    CREATE TABLE raw_orders (
      raw_seq INTEGER PRIMARY KEY, order_id TEXT, customer_id TEXT, store_id TEXT,
      rider_id TEXT, city TEXT, created_at TEXT, source_system TEXT, status TEXT,
      gmv REAL, discount REAL, delivery_fee REAL, promo_code TEXT,
      promised_minutes REAL, delivered_minutes REAL, is_test TEXT
    );
    CREATE TABLE raw_customers (customer_id TEXT PRIMARY KEY, city TEXT, signup_date TEXT);
    CREATE TABLE raw_stores (store_id TEXT PRIMARY KEY, city TEXT, night_enabled TEXT);
    CREATE TABLE raw_riders (rider_id TEXT PRIMARY KEY, city TEXT);
    CREATE TABLE experiment_assignment (customer_id TEXT PRIMARY KEY, experiment_group TEXT, assigned_at TEXT);
    CREATE TABLE rider_cost (hour INTEGER PRIMARY KEY, rider_cost_per_order REAL);
    CREATE TABLE staged_orders (
      raw_seq INTEGER PRIMARY KEY, order_id TEXT, base_order_id TEXT, customer_id TEXT,
      store_id TEXT, rider_id TEXT, city_raw TEXT, city_clean TEXT, created_at_raw TEXT,
      created_ist TEXT, local_date TEXT, local_hour INTEGER, hour_band TEXT, hour_band_sort INTEGER,
      day_part TEXT, week_start TEXT, launch_week INTEGER, is_utc INTEGER, source_system TEXT,
      status TEXT, gmv REAL, discount REAL, delivery_fee REAL, promo_code TEXT,
      promised_minutes REAL, delivered_minutes REAL, is_test INTEGER
    );
    """)


def load_raw_data(con: sqlite3.Connection) -> None:
    with (ROOT / "orders.csv").open(newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        rows = []
        staged = []
        for raw_seq, r in enumerate(reader, start=1):
            rows.append((raw_seq, r["order_id"], r["customer_id"], r["store_id"], r["rider_id"],
                         r["city"], r["created_at"], r["source_system"], r["status"],
                         float(r["gmv"]), float(r["discount"]), float(r["delivery_fee"]), r["promo_code"],
                         float(r["promised_minutes"]), float(r["delivered_minutes"]) if r["delivered_minutes"] else None,
                         r["is_test"]))
            local_dt, utc_flag = parse_ist(r["created_at"])
            city = canon_city(r["city"])
            band, band_sort = hour_band(local_dt.hour)
            local_day = local_dt.date()
            week_start = local_day - timedelta(days=local_day.weekday())
            base_id = r["order_id"][:-2] if r["order_id"].endswith("-R") else r["order_id"]
            is_test = 1 if r["is_test"].strip().lower() == "true" else 0
            staged.append((raw_seq, r["order_id"], base_id, r["customer_id"], r["store_id"], r["rider_id"],
                           r["city"], city, r["created_at"], local_dt.strftime("%Y-%m-%d %H:%M:%S"),
                           local_day.isoformat(), local_dt.hour, band, band_sort,
                           "night" if local_dt.hour < 4 else "day", week_start.isoformat(),
                           ((local_day - LAUNCH_DATE).days // 7 + 1) if local_day >= LAUNCH_DATE else None,
                           utc_flag, r["source_system"], r["status"], float(r["gmv"]),
                           float(r["discount"]), float(r["delivery_fee"]), r["promo_code"],
                           float(r["promised_minutes"]), float(r["delivered_minutes"]) if r["delivered_minutes"] else None,
                           is_test))
    con.executemany("INSERT INTO raw_orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
    con.executemany("INSERT INTO staged_orders VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", staged)

    def load_simple(filename: str, table: str, columns: list[str]) -> None:
        with (ROOT / filename).open(newline="", encoding="utf-8-sig") as f:
            data = list(csv.DictReader(f))
        con.executemany(
            f"INSERT INTO {table} ({','.join(columns)}) VALUES ({','.join('?' for _ in columns)})",
            [tuple(r[c] for c in columns) for r in data],
        )

    load_simple("customers.csv", "raw_customers", ["customer_id", "city", "signup_date"])
    load_simple("stores.csv", "raw_stores", ["store_id", "city", "night_enabled"])
    load_simple("riders.csv", "raw_riders", ["rider_id", "city"])
    load_simple("experiment_assignment.csv", "experiment_assignment", ["customer_id", "experiment_group", "assigned_at"])
    with (ROOT / "cost_rider_by_hour.csv").open(newline="", encoding="utf-8-sig") as f:
        costs = [(int(r["hour"]), float(r["rider_cost_per_order"])) for r in csv.DictReader(f)]
    con.executemany("INSERT INTO rider_cost VALUES (?,?)", costs)


def build_analysis_tables(con: sqlite3.Connection, costs: dict) -> dict[str, int | float | str]:
    con.executescript(f"""
    CREATE TABLE dedup_orders AS
    WITH ranked AS (
      SELECT s.*, ROW_NUMBER() OVER (
        PARTITION BY order_id
        ORDER BY CASE source_system WHEN 'app' THEN 0 ELSE 1 END, raw_seq
      ) AS rn
      FROM staged_orders s
    ) SELECT * FROM ranked WHERE rn = 1;

    CREATE TABLE dim_customers AS
      SELECT customer_id, '{""}' AS city_clean, signup_date FROM raw_customers;
    UPDATE dim_customers
      SET city_clean = CASE lower(trim((SELECT city FROM raw_customers rc WHERE rc.customer_id=dim_customers.customer_id)))
        WHEN 'bengaluru' THEN 'Bengaluru' WHEN 'bangalore' THEN 'Bengaluru' WHEN 'blr' THEN 'Bengaluru'
        WHEN 'mumbai' THEN 'Mumbai' WHEN 'bombay' THEN 'Mumbai'
        WHEN 'gurugram' THEN 'Gurugram' WHEN 'gurgaon' THEN 'Gurugram'
        WHEN 'hyderabad' THEN 'Hyderabad' WHEN 'hyd' THEN 'Hyderabad' END;
    CREATE TABLE dim_stores AS
      SELECT store_id,
        CASE lower(trim(city))
          WHEN 'bengaluru' THEN 'Bengaluru' WHEN 'bangalore' THEN 'Bengaluru' WHEN 'blr' THEN 'Bengaluru'
          WHEN 'mumbai' THEN 'Mumbai' WHEN 'bombay' THEN 'Mumbai'
          WHEN 'gurugram' THEN 'Gurugram' WHEN 'gurgaon' THEN 'Gurugram'
          WHEN 'hyderabad' THEN 'Hyderabad' WHEN 'hyd' THEN 'Hyderabad' END AS city_clean,
        CASE lower(night_enabled) WHEN 'true' THEN 1 ELSE 0 END AS night_enabled
      FROM raw_stores;

    CREATE TABLE clean_delivered AS
      SELECT * FROM dedup_orders WHERE status = 'DELIVERED' AND is_test = 0;

    CREATE TABLE linked_refunds AS
      SELECT r.order_id AS refund_order_id, r.base_order_id AS order_id, r.gmv AS refund_gmv_raw,
             -r.gmv AS refund_amount, d.city_clean AS parent_city, d.created_ist AS parent_created_ist,
             d.local_date AS parent_local_date, d.day_part AS parent_day_part
      FROM dedup_orders r
      JOIN clean_delivered d ON d.order_id = r.base_order_id
      WHERE r.status = 'REFUNDED' AND r.is_test = 0;

    CREATE TABLE refund_agg AS
      SELECT order_id, SUM(refund_amount) AS refund_amount
      FROM linked_refunds GROUP BY order_id;

    CREATE TABLE analysis_orders AS
      SELECT d.order_id, d.customer_id, d.store_id, d.rider_id, d.city_clean AS city,
             d.created_ist, d.local_date, d.local_hour, d.hour_band, d.hour_band_sort,
             d.day_part, d.week_start, d.launch_week, d.source_system, d.gmv, d.discount,
             d.delivery_fee, d.promo_code, d.promised_minutes, d.delivered_minutes,
             CASE WHEN d.delivered_minutes <= d.promised_minutes THEN 1 ELSE 0 END AS on_time,
             COALESCE(ra.refund_amount, 0.0) AS refund_amount,
             d.gmv - COALESCE(ra.refund_amount, 0.0) AS net_gmv,
             {costs['gross_margin_on_goods']} * (d.gmv - d.discount - COALESCE(ra.refund_amount, 0.0)) + d.delivery_fee AS net_revenue,
             rc.rider_cost_per_order AS rider_cost,
             {costs['packaging_cost_per_order']} AS packaging_cost,
             {costs['gross_margin_on_goods']} * (d.gmv - d.discount - COALESCE(ra.refund_amount, 0.0)) + d.delivery_fee - rc.rider_cost_per_order - {costs['packaging_cost_per_order']} AS base_margin,
             CASE WHEN d.created_ist >= '{LAUNCH_TS}' THEN 1 ELSE 0 END AS since_launch,
             ea.experiment_group
      FROM clean_delivered d
      LEFT JOIN refund_agg ra ON ra.order_id = d.order_id
      JOIN rider_cost rc ON rc.hour = d.local_hour
      LEFT JOIN experiment_assignment ea ON ea.customer_id = d.customer_id;

    CREATE INDEX idx_analysis_period ON analysis_orders(since_launch, city, day_part);
    CREATE INDEX idx_analysis_customer ON analysis_orders(customer_id);
    CREATE INDEX idx_analysis_storedate ON analysis_orders(store_id, local_date);
    """)

    max_date = datetime.strptime(scalar(con, "SELECT MAX(local_date) FROM analysis_orders"), "%Y-%m-%d").date()
    stores = sql_rows(con, "SELECT store_id, city_clean FROM dim_stores WHERE night_enabled=1 ORDER BY store_id")
    counts = {(r["store_id"], r["local_date"]): r for r in sql_rows(con, """
        SELECT store_id, local_date, COUNT(*) AS orders, SUM(base_margin) AS base_margin
        FROM analysis_orders WHERE since_launch=1 AND day_part='night'
        GROUP BY store_id, local_date
    """)}
    con.execute("""CREATE TABLE night_store_nights (
       local_date TEXT, store_id TEXT, city TEXT, delivered_order_count INTEGER,
       base_margin REAL, store_cost REAL, is_zero_order INTEGER,
       PRIMARY KEY(local_date, store_id))""")
    grid = []
    cursor = LAUNCH_DATE
    while cursor <= max_date:
        for s in stores:
            match = counts.get((s["store_id"], cursor.isoformat()))
            n = int(match["orders"]) if match else 0
            grid.append((cursor.isoformat(), s["store_id"], s["city_clean"], n,
                         float(match["base_margin"]) if match else 0.0,
                         costs["night_store_cost_per_store_per_night_inr"], 1 if n == 0 else 0))
        cursor += timedelta(days=1)
    con.executemany("INSERT INTO night_store_nights VALUES (?,?,?,?,?,?,?)", grid)
    con.executescript("""
    CREATE TABLE unit_economics_hour_city AS
    WITH order_agg AS (
      SELECT city, hour_band, hour_band_sort, day_part,
        COUNT(*) AS delivered_orders, SUM(gmv) AS gmv, SUM(discount) AS discounts,
        SUM(refund_amount) AS refunded_gmv, SUM(net_gmv) AS net_gmv,
        SUM(net_revenue) AS net_revenue, SUM(rider_cost) AS rider_cost,
        SUM(packaging_cost) AS packaging_cost, SUM(base_margin) AS base_margin
      FROM analysis_orders WHERE since_launch=1
      GROUP BY city, hour_band, hour_band_sort, day_part
    ), fixed_cost AS (
      SELECT city, SUM(store_cost) AS night_store_cost,
        SUM(is_zero_order) AS zero_order_store_nights
      FROM night_store_nights GROUP BY city
    )
    SELECT o.*, CASE WHEN o.day_part='night' THEN f.night_store_cost ELSE 0 END AS night_store_cost,
      CASE WHEN o.day_part='night' THEN f.zero_order_store_nights ELSE 0 END AS zero_order_store_nights,
      o.base_margin - CASE WHEN o.day_part='night' THEN f.night_store_cost ELSE 0 END AS contribution_margin,
      (o.base_margin - CASE WHEN o.day_part='night' THEN f.night_store_cost ELSE 0 END) / o.delivered_orders AS contribution_margin_per_order
    FROM order_agg o LEFT JOIN fixed_cost f ON o.city=f.city;

    CREATE TABLE experiment_user_outcomes AS
    WITH pre AS (
      SELECT customer_id, COUNT(*) AS pre_orders
      FROM analysis_orders WHERE since_launch=0 GROUP BY customer_id
    ), post AS (
      SELECT customer_id, COUNT(*) AS night_orders, SUM(gmv) AS gmv,
        SUM(net_gmv) AS net_gmv, SUM(refund_amount) AS refunds,
        SUM(base_margin) AS direct_margin
      FROM analysis_orders WHERE since_launch=1 AND day_part='night' GROUP BY customer_id
    )
    SELECT ea.customer_id, ea.experiment_group, dc.city_clean AS city, dc.signup_date,
      CAST(julianday('2026-09-28') - julianday(dc.signup_date) AS INTEGER) AS tenure_days,
      COALESCE(pre.pre_orders,0) AS pre_orders, COALESCE(post.night_orders,0) AS night_orders,
      COALESCE(post.gmv,0) AS gmv, COALESCE(post.net_gmv,0) AS net_gmv,
      COALESCE(post.refunds,0) AS refunds, COALESCE(post.direct_margin,0) AS direct_margin
    FROM experiment_assignment ea
    JOIN dim_customers dc ON dc.customer_id=ea.customer_id
    LEFT JOIN pre ON pre.customer_id=ea.customer_id
    LEFT JOIN post ON post.customer_id=ea.customer_id;

    CREATE TABLE weekly_experiment_user_outcomes AS
    WITH weeks AS (SELECT DISTINCT week_start FROM analysis_orders WHERE since_launch=1 AND day_part='night'),
    post AS (
      SELECT customer_id, week_start, COUNT(*) AS night_orders
      FROM analysis_orders WHERE since_launch=1 AND day_part='night'
      GROUP BY customer_id, week_start
    )
    SELECT ea.customer_id, ea.experiment_group, w.week_start,
      COALESCE(post.night_orders,0) AS night_orders
    FROM experiment_assignment ea CROSS JOIN weeks w
    LEFT JOIN post ON post.customer_id=ea.customer_id AND post.week_start=w.week_start;
    """)
    return {"max_date": max_date.isoformat(), "night_store_nights": len(grid), "night_enabled_stores": len(stores)}


QUESTION_SQL = {
"Q1": """-- Q1: cleaned delivered orders, all available data
SELECT COUNT(*) AS cleaned_delivered_orders
FROM analysis_orders;""",
"Q2": """-- Q2: net GMV by city since launch; refund amounts are linked to the parent order
SELECT city, ROUND(SUM(net_gmv),2) AS net_gmv_inr
FROM analysis_orders
WHERE since_launch=1
GROUP BY city
ORDER BY net_gmv_inr DESC;""",
"Q3": """-- Q3: night share uses 00:00 <= IST time < 04:00
SELECT 100.0 * SUM(CASE WHEN day_part='night' THEN 1 ELSE 0 END) / COUNT(*) AS night_order_share_pct
FROM analysis_orders
WHERE since_launch=1;""",
"Q4": """-- Q4: delivered-order GMV AOV, before refund adjustment as requested (GMV)
SELECT day_part, ROUND(AVG(gmv),2) AS average_order_value_inr
FROM analysis_orders
WHERE since_launch=1
GROUP BY day_part
ORDER BY CASE day_part WHEN 'night' THEN 1 ELSE 2 END;""",
"Q5": """-- Q5: on-time means delivered_minutes <= promised_minutes
SELECT day_part, 100.0 * AVG(on_time) AS on_time_pct
FROM analysis_orders
WHERE since_launch=1
GROUP BY day_part
ORDER BY CASE day_part WHEN 'night' THEN 1 ELSE 2 END;""",
"Q6": """-- Q6: CM includes all night-enabled store-nights, including zero-order nights
WITH orders AS (
  SELECT day_part, COUNT(*) AS orders, SUM(base_margin) AS base_margin
  FROM analysis_orders WHERE since_launch=1 GROUP BY day_part
), night_fixed AS (SELECT SUM(store_cost) AS cost FROM night_store_nights)
SELECT o.day_part, o.orders,
  ROUND(o.base_margin - CASE WHEN o.day_part='night' THEN (SELECT cost FROM night_fixed) ELSE 0 END,2) AS contribution_margin_inr,
  ROUND((o.base_margin - CASE WHEN o.day_part='night' THEN (SELECT cost FROM night_fixed) ELSE 0 END) / o.orders,2) AS contribution_margin_per_order_inr
FROM orders o
ORDER BY CASE o.day_part WHEN 'night' THEN 1 ELSE 2 END;""",
"Q7": """-- Q7: city night CM/order also charges each city's full enabled-store-night cost
WITH orders AS (
  SELECT city, COUNT(*) AS orders, SUM(base_margin) AS base_margin
  FROM analysis_orders WHERE since_launch=1 AND day_part='night' GROUP BY city
), fixed AS (SELECT city, SUM(store_cost) AS store_cost FROM night_store_nights GROUP BY city)
SELECT o.city, ROUND((o.base_margin-f.store_cost)/o.orders,2) AS contribution_margin_per_night_order_inr
FROM orders o JOIN fixed f ON f.city=o.city
ORDER BY contribution_margin_per_night_order_inr ASC;""",
"Q8": """-- Q8: customer repeat rate among customers with at least one night delivered order
WITH customer_night_orders AS (
  SELECT customer_id, COUNT(*) AS night_orders
  FROM analysis_orders WHERE since_launch=1 AND day_part='night' GROUP BY customer_id
)
SELECT 100.0 * SUM(CASE WHEN night_orders>=2 THEN 1 ELSE 0 END)/COUNT(*) AS night_repeat_rate_pct
FROM customer_night_orders;""",
"Q9": """-- Q9: refunds are assigned to the parent order's IST day/night and amount is positive here
SELECT day_part, 100.0 * SUM(refund_amount)/SUM(gmv) AS refund_rate_pct
FROM analysis_orders
WHERE since_launch=1
GROUP BY day_part
ORDER BY CASE day_part WHEN 'night' THEN 1 ELSE 2 END;""",
"Q10": """-- Q10: one retained row per raw order_id, including refund IDs with -R suffix
SELECT (SELECT COUNT(*) FROM staged_orders) - (SELECT COUNT(*) FROM dedup_orders) AS duplicate_rows_removed;""",
"Q11": """-- Q11: raw records stamped with UTC ISO suffix Z
SELECT COUNT(*) AS utc_stamped_raw_rows
FROM staged_orders WHERE is_utc=1;""",
"Q12": """-- Q12: all assigned users are denominators, so zero-order users remain in the result
WITH outcomes AS (
  SELECT ea.customer_id, ea.experiment_group, COUNT(ao.order_id) AS night_orders
  FROM experiment_assignment ea
  LEFT JOIN analysis_orders ao ON ao.customer_id=ea.customer_id
    AND ao.since_launch=1 AND ao.day_part='night'
  GROUP BY ea.customer_id, ea.experiment_group
), group_rates AS (
  SELECT experiment_group, COUNT(*) AS assigned_users, SUM(night_orders) AS night_orders,
    1.0*SUM(night_orders)/COUNT(*) AS orders_per_assigned_user
  FROM outcomes GROUP BY experiment_group
)
SELECT experiment_group, assigned_users, night_orders, orders_per_assigned_user,
  100.0*(orders_per_assigned_user/(SELECT orders_per_assigned_user FROM group_rates WHERE experiment_group='control')-1) AS lift_vs_control_pct
FROM group_rates ORDER BY experiment_group;""",
}


def execute_question_queries(con: sqlite3.Connection) -> dict[str, list[sqlite3.Row]]:
    out: dict[str, list[sqlite3.Row]] = {}
    for name, query in QUESTION_SQL.items():
        executable = "\n".join(line for line in query.splitlines() if not line.strip().startswith("--"))
        out[name] = con.execute(executable).fetchall()
    return out


def write_queries() -> None:
    text = "-- Supporting SQL queries for outputs/night_owl_analysis.sqlite\n-- Run after run_analysis.py. Queries are numbered to match M3_answers.md.\n\n"
    text += "\n\n".join(v for v in QUESTION_SQL.values()) + "\n"
    (OUT / "queries.sql").write_text(text, encoding="utf-8")


def write_m1(con: sqlite3.Connection, context: dict) -> None:
    raw = scalar(con, "SELECT COUNT(*) FROM staged_orders")
    dedup = scalar(con, "SELECT COUNT(*) FROM dedup_orders")
    test_raw = scalar(con, "SELECT COUNT(*) FROM staged_orders WHERE is_test=1")
    test_dedup = scalar(con, "SELECT COUNT(*) FROM dedup_orders WHERE is_test=1")
    delivered_raw = scalar(con, "SELECT COUNT(*) FROM staged_orders WHERE status='DELIVERED'")
    delivered_dedup = scalar(con, "SELECT COUNT(*) FROM dedup_orders WHERE status='DELIVERED'")
    clean = scalar(con, "SELECT COUNT(*) FROM clean_delivered")
    refunds_raw = scalar(con, "SELECT COUNT(*) FROM staged_orders WHERE status='REFUNDED'")
    refund_dedup = scalar(con, "SELECT COUNT(*) FROM dedup_orders WHERE status='REFUNDED'")
    refunds_linked = scalar(con, "SELECT COUNT(*) FROM linked_refunds")
    cancelled = scalar(con, "SELECT COUNT(*) FROM staged_orders WHERE status='CANCELLED'")
    utc = scalar(con, "SELECT COUNT(*) FROM staged_orders WHERE is_utc=1")
    city_changed = scalar(con, "SELECT COUNT(*) FROM staged_orders WHERE trim(city_raw) <> city_clean")
    variants = scalar(con, "SELECT COUNT(DISTINCT city_raw) FROM staged_orders")
    zero_nights = scalar(con, "SELECT COUNT(*) FROM night_store_nights WHERE is_zero_order=1")
    issues = [
        ["Duplicate order IDs", f"{raw-dedup:,} rows", "Retained one deterministic row per `order_id` after IST/city normalization (app preference, then input order).", f"{raw:,} raw rows → {dedup:,} de-duplicated rows"],
        ["UTC mixed with local timestamps", f"{utc:,} rows", "Converted ISO `Z` values from UTC to IST before launch/night classification; unmarked timestamps are treated as IST per source convention.", "All analysis timestamps are IST"],
        ["City spelling / case variants", f"{variants} raw labels; {city_changed:,} rows changed", "Mapped variants to Bengaluru, Mumbai, Gurugram, or Hyderabad and reconciled to store city.", "4 canonical cities"],
        ["Test orders", f"{test_raw:,} raw rows; {test_dedup:,} after de-duplication", "Excluded flagged tests from delivered orders and from refund linkage.", f"Delivered {delivered_dedup:,} → clean delivered {clean:,}"],
        ["Refund rows are negative and separate", f"{refunds_raw:,} raw; {refund_dedup:,} after de-duplication", "Linked `O…-R` rows to the retained parent order; attributed refund value to the parent’s IST city, time and day/night.", f"{refunds_linked:,} non-test refunds linked"],
        ["Cancelled rows", f"{cancelled:,} raw rows", "Excluded from delivered-order metrics; kept in raw staging for auditability.", "Not counted as delivered"],
        ["Zero-order store-nights", f"{zero_nights:,} of {context['night_store_nights']:,} enabled store-nights", "Generated every enabled-store × local-night from launch through the final observed IST date and charged its ₹2,300 fixed cost.", "Included in night CM"],
    ]
    reconciliation = [
        ["Raw rows", f"{raw:,}"], ["After one-row-per-order-ID de-duplication", f"{dedup:,}"],
        ["Delivered rows before test exclusion", f"{delivered_dedup:,}"],
        ["Clean delivered rows", f"{clean:,}"],
        ["Linked refund rows (not part of delivered count)", f"{refunds_linked:,}"],
    ]
    text = "# M1 — Data quality, repairs and reconciliation\n\n"
    text += "The raw inputs remain unchanged. The workflow writes only derived artifacts under `outputs/`. A duplicate means an additional raw row sharing the same `order_id`; all 3,702 duplicate groups had no remaining field conflict after IST conversion and canonical-city mapping.\n\n"
    text += table_md(["Issue", "Affected rows", "Fix applied", "Before → after"], issues)
    text += "\n\n## Counts\n\n" + table_md(["Stage", "Rows"], reconciliation)
    text += "\n\n## Key boundary decisions\n\n"
    text += f"- Night is `00:00:00 <= IST time < 04:00:00`; 04:00 onward is day. Launch is `{LAUNCH_TS} IST`.\n"
    text += f"- The final observed IST date is `{context['max_date']}`. The store-night grid therefore runs from 2026-09-28 through {context['max_date']} inclusive. The final date has an observed night window; no unobserved future nights are charged.\n"
    text += "- Refunds are not treated as extra delivered orders. Their negative GMV is applied to the matching parent order for net GMV, refund rate and net-revenue/margin calculations; delivery fee is not refunded because refund rows carry zero fee.\n"
    (OUT / "M1_data_quality.md").write_text(text + "\n", encoding="utf-8")


def write_m2(con: sqlite3.Connection) -> None:
    rows = sql_rows(con, "SELECT * FROM unit_economics_hour_city ORDER BY city, hour_band_sort")
    headers = ["City", "Hour band (IST)", "Orders", "GMV", "Refunded GMV", "Net revenue", "Rider", "Packaging", "Night store", "CM", "CM/order"]
    vals = []
    for r in rows:
        vals.append([r["city"], r["hour_band"], fmt_num(r["delivered_orders"]), fmt_inr(r["gmv"]), fmt_inr(r["refunded_gmv"]),
                     fmt_inr(r["net_revenue"]), fmt_inr(r["rider_cost"]), fmt_inr(r["packaging_cost"]), fmt_inr(r["night_store_cost"]),
                     fmt_inr(r["contribution_margin"]), fmt_inr(r["contribution_margin_per_order"], 2)])
    text = "# M2 — Unit economics by IST hour band and city\n\n"
    text += "Period: delivered, non-test orders since launch. Net revenue is `22% × (GMV − discount − linked refund) + delivery fee`; CM subtracts rider and packaging costs. Night rows also subtract every city’s enabled store-night fixed cost, including zero-order store-nights.\n\n"
    text += table_md(headers, vals) + "\n"
    (OUT / "M2_unit_economics.md").write_text(text, encoding="utf-8")
    with (OUT / "M2_unit_economics.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow([x[0] for x in con.execute("SELECT * FROM unit_economics_hour_city LIMIT 1").description])
        writer.writerows([tuple(r) for r in rows])


def write_m3(con: sqlite3.Connection, q: dict[str, list[sqlite3.Row]]) -> dict[str, object]:
    q1 = q["Q1"][0][0]
    q2 = q["Q2"]
    q3 = q["Q3"][0][0] / 100
    q4 = {r["day_part"]: r["average_order_value_inr"] for r in q["Q4"]}
    q5 = {r["day_part"]: r["on_time_pct"] / 100 for r in q["Q5"]}
    q6 = {r["day_part"]: r for r in q["Q6"]}
    q7 = q["Q7"]
    q8 = q["Q8"][0][0] / 100
    q9 = {r["day_part"]: r["refund_rate_pct"] / 100 for r in q["Q9"]}
    q10 = q["Q10"][0][0]
    q11 = q["Q11"][0][0]
    q12 = {r["experiment_group"]: r for r in q["Q12"]}
    rank = "; ".join(f"{i+1}. {r['city']} {fmt_inr(r['net_gmv_inr'])}" for i, r in enumerate(q2))
    cm_parts = "; ".join(f"{part}: {fmt_inr(r['contribution_margin_per_order_inr'],2)}/order ({fmt_inr(r['contribution_margin_inr'])} total)" for part, r in q6.items())
    exp = q12["free_delivery"]
    ctl = q12["control"]
    q12_answer = (f"Free delivery: {fmt_num(exp['night_orders'])} orders / {fmt_num(exp['assigned_users'])} users = {exp['orders_per_assigned_user']:.4f}; "
                  f"control: {fmt_num(ctl['night_orders'])} / {fmt_num(ctl['assigned_users'])} = {ctl['orders_per_assigned_user']:.4f}; "
                  f"lift {fmt_pct(exp['lift_vs_control_pct']/100)}.")
    answers = [
        ["1", "How many delivered orders after cleaning?", f"{q1:,} delivered non-test orders.", "Q1"],
        ["2", "Net GMV by city since launch", rank, "Q2"],
        ["3", "Night share since launch", fmt_pct(q3), "Q3"],
        ["4", "AOV (GMV) by day part", f"Night {fmt_inr(q4['night'],2)}; day {fmt_inr(q4['day'],2)}.", "Q4"],
        ["5", "On-time % by day part", f"Night {fmt_pct(q5['night'])}; day {fmt_pct(q5['day'])}.", "Q5"],
        ["6", "Contribution margin per order", cm_parts, "Q6"],
        ["7", "Most negative city CM/night order", f"{q7[0]['city']}: {fmt_inr(q7[0]['contribution_margin_per_night_order_inr'],2)} per night order.", "Q7"],
        ["8", "Night repeat rate", fmt_pct(q8), "Q8"],
        ["9", "Refund rate", f"Night {fmt_pct(q9['night'])}; day {fmt_pct(q9['day'])}.", "Q9"],
        ["10", "Duplicate order rows removed", f"{q10:,} rows.", "Q10"],
        ["11", "Raw UTC-stamped rows", f"{q11:,} rows.", "Q11"],
        ["12", "Experiment orders / assigned user", q12_answer, "Q12"],
    ]
    text = "# M3 — Business questions\n\nAll answers use the cleaned delivered-order table. Each row includes its executable SQLite query; the same queries are also in [`queries.sql`](queries.sql). Monetary values are INR.\n\n"
    answer_rows = []
    for number, question, answer, query_id in answers:
        statement = " ".join(line.strip() for line in QUESTION_SQL[query_id].splitlines() if not line.strip().startswith("--"))
        answer_rows.append([number, question, answer, f"<code>{html.escape(statement)}</code>"])
    text += table_md(["#", "Question", "Answer", "Supporting SQL query"], answer_rows)
    text += "\n\n## Interpretation notes\n\n- Q4 explicitly asks for GMV AOV, so it is order GMV before the separately reported refund adjustment.\n- Q6 and Q7 use net-revenue after linked refunds and fully include the fixed cost of zero-order store-nights.\n- Q12 keeps every assigned customer in the denominator, including customers with zero night orders.\n"
    (OUT / "M3_answers.md").write_text(text + "\n", encoding="utf-8")
    return {"q1": q1, "q2": q2, "q3": q3, "q4": q4, "q5": q5, "q6": q6, "q7": q7, "q8": q8, "q9": q9, "q10": q10, "q11": q11, "q12": q12}


def write_m4(con: sqlite3.Connection) -> dict[str, object]:
    user_rows = sql_rows(con, "SELECT * FROM experiment_user_outcomes")
    groups = {g: [r for r in user_rows if r["experiment_group"] == g] for g in ["free_delivery", "control"]}
    free, control = groups["free_delivery"], groups["control"]
    conversion = mean_test([float(r["night_orders"] > 0) for r in free], [float(r["night_orders"] > 0) for r in control])
    frequency = mean_test([float(r["night_orders"]) for r in free], [float(r["night_orders"]) for r in control])
    aov = ratio_test([(float(r["gmv"]), float(r["night_orders"])) for r in free], [(float(r["gmv"]), float(r["night_orders"])) for r in control])
    margin_user = mean_test([float(r["direct_margin"]) for r in free], [float(r["direct_margin"]) for r in control])
    margin_order = ratio_test([(float(r["direct_margin"]), float(r["night_orders"])) for r in free], [(float(r["direct_margin"]), float(r["night_orders"])) for r in control])

    # Randomisation checks: city distribution, customer tenure, and pre-period delivered orders.
    city_counts = [[sum(r["city"] == city for r in groups[g]) for city in CITY_ORDER] for g in ["free_delivery", "control"]]
    chi, df, city_p = chi_square_p(city_counts)
    tenure = mean_test([float(r["tenure_days"]) for r in free], [float(r["tenure_days"]) for r in control])
    pre = mean_test([float(r["pre_orders"]) for r in free], [float(r["pre_orders"]) for r in control])
    def smd(a: list[float], b: list[float]) -> float:
        va = statistics.variance(a) if len(a) > 1 else 0.0
        vb = statistics.variance(b) if len(b) > 1 else 0.0
        denom = math.sqrt((va + vb) / 2)
        return (statistics.fmean(a) - statistics.fmean(b)) / denom if denom else 0.0
    tenure_smd = smd([float(r["tenure_days"]) for r in free], [float(r["tenure_days"]) for r in control])
    pre_smd = smd([float(r["pre_orders"]) for r in free], [float(r["pre_orders"]) for r in control])

    outcome_rows = [
        ["Conversion (≥1 night order)", fmt_pct(conversion['a']), fmt_pct(conversion['b']), f"{100*conversion['diff']:.1f} pp", f"[{100*conversion['lo']:.1f}, {100*conversion['hi']:.1f}] pp", fmt_p(conversion['p'])],
        ["Frequency (night orders / assigned user)", f"{frequency['a']:.4f}", f"{frequency['b']:.4f}", f"{frequency['diff']:.4f} ({fmt_pct(frequency['diff']/frequency['b'])})", f"[{frequency['lo']:.4f}, {frequency['hi']:.4f}]", fmt_p(frequency['p'])],
        ["AOV (GMV / night order)", fmt_inr(aov['a'],2), fmt_inr(aov['b'],2), fmt_inr(aov['diff'],2), f"[{fmt_inr(aov['lo'],2)}, {fmt_inr(aov['hi'],2)}]", fmt_p(aov['p'])],
        ["Direct margin / assigned user", fmt_inr(margin_user['a'],2), fmt_inr(margin_user['b'],2), fmt_inr(margin_user['diff'],2), f"[{fmt_inr(margin_user['lo'],2)}, {fmt_inr(margin_user['hi'],2)}]", fmt_p(margin_user['p'])],
        ["Direct margin / night order", fmt_inr(margin_order['a'],2), fmt_inr(margin_order['b'],2), fmt_inr(margin_order['diff'],2), f"[{fmt_inr(margin_order['lo'],2)}, {fmt_inr(margin_order['hi'],2)}]", fmt_p(margin_order['p'])],
    ]
    balance = [
        ["Assigned users", f"{len(free):,}", f"{len(control):,}", "—", "—"],
        ["City distribution", "; ".join(f"{city}: {city_counts[0][i]/len(free):.1%}" for i, city in enumerate(CITY_ORDER)), "; ".join(f"{city}: {city_counts[1][i]/len(control):.1%}" for i, city in enumerate(CITY_ORDER)), f"χ²={chi:.2f}, df={df}", fmt_p(city_p)],
        ["Tenure at launch (days)", f"{tenure['a']:.1f}", f"{tenure['b']:.1f}", f"diff {tenure['diff']:.2f}; SMD {tenure_smd:.3f}", fmt_p(tenure['p'])],
        ["Pre-launch delivered orders / user", f"{pre['a']:.3f}", f"{pre['b']:.3f}", f"diff {pre['diff']:.3f}; SMD {pre_smd:.3f}", fmt_p(pre['p'])],
    ]

    weekly = []
    for week in sql_rows(con, "SELECT DISTINCT week_start FROM weekly_experiment_user_outcomes ORDER BY week_start"):
        start = week["week_start"]
        rows = sql_rows(con, "SELECT experiment_group, night_orders FROM weekly_experiment_user_outcomes WHERE week_start=?", (start,))
        a = [float(r["night_orders"]) for r in rows if r["experiment_group"] == "free_delivery"]
        b = [float(r["night_orders"]) for r in rows if r["experiment_group"] == "control"]
        t = mean_test(a, b)
        observed_dates = sql_rows(con, "SELECT MIN(local_date) AS mn, MAX(local_date) AS mx FROM analysis_orders WHERE since_launch=1 AND day_part='night' AND week_start=?", (start,))[0]
        week_end = (datetime.strptime(start, "%Y-%m-%d").date() + timedelta(days=6)).isoformat()
        note = "partial observed week" if observed_dates["mx"] != week_end else "full week"
        weekly.append([start, note, f"{t['a']:.4f}", f"{t['b']:.4f}", fmt_pct(t['diff']/t['b']) if t['b'] else "—", f"[{t['lo']:.4f}, {t['hi']:.4f}]", fmt_p(t['p'])])
    total_fixed = scalar(con, "SELECT SUM(store_cost) FROM night_store_nights")
    text = "# M4 — Free-delivery experiment\n\n"
    text += "**Population and estimand.** All 42,000 assigned customers remain in denominators. Outcomes use cleaned delivered night orders since the 2026-09-28 IST launch. Treatment effect is free-delivery minus control. CIs are two-sided 95% normal/Welch large-sample intervals; p-values are two-sided, exploratory and unadjusted for multiple comparisons. AOV and margin/order use a customer-clustered delta-method ratio, so repeated orders by the same user are not treated as independent.\n\n"
    text += "## Randomisation checks\n\n" + table_md(["Check", "Free delivery", "Control", "Difference / statistic", "p-value"], balance) + "\n\n"
    text += "These observed covariates do not prove randomisation, but they are the checks available in the supplied files. No assignment mechanism or exposure log was provided.\n\n"
    text += "## Outcomes\n\n" + table_md(["Metric", "Free delivery", "Control", "Treatment − control", "95% CI", "p-value"], outcome_rows) + "\n\n"
    text += f"**Margin scope.** Direct margin uses revenue after linked refunds less rider and packaging costs. It intentionally excludes the shared fixed night-store cost from the group comparison: the supplied data cannot identify which treatment group caused a given store-night to be open. The programme-level fixed night-store expense is {fmt_inr(total_fixed)} and is fully included in M2/M3 CM.\n\n"
    text += "## Weekly novelty / persistence\n\n" + table_md(["Week of", "Coverage", "Free orders/user", "Control orders/user", "Lift", "95% CI of difference", "p-value"], weekly) + "\n\n"
    text += "A decline or change across weeks is descriptive evidence about novelty, not a causal time-trend estimate: the final calendar week is explicitly flagged when data cover fewer than seven night dates.\n"
    (OUT / "M4_experiment.md").write_text(text, encoding="utf-8")
    return {"conversion": conversion, "frequency": frequency, "aov": aov, "margin_user": margin_user, "margin_order": margin_order, "city_p": city_p, "weekly": weekly, "total_fixed": total_fixed, "n_free": len(free), "n_control": len(control)}


def build_dashboard_data(con: sqlite3.Connection, context: dict) -> dict:
    rows = sql_rows(con, """
      SELECT local_date, week_start, city, store_id, hour_band, hour_band_sort, day_part,
        COALESCE(experiment_group,'unassigned') AS experiment_group,
        COUNT(*) AS orders, SUM(gmv) AS gmv, SUM(discount) AS discount,
        SUM(refund_amount) AS refunds, SUM(net_gmv) AS net_gmv, SUM(net_revenue) AS net_revenue,
        SUM(rider_cost) AS rider_cost, SUM(packaging_cost) AS packaging_cost,
        SUM(base_margin) AS base_margin, SUM(on_time) AS on_time
      FROM analysis_orders GROUP BY local_date, week_start, city, store_id, hour_band, hour_band_sort, day_part, COALESCE(experiment_group,'unassigned')
    """)
    nights = sql_rows(con, "SELECT * FROM night_store_nights")
    assigned = sql_rows(con, "SELECT experiment_group, city, COUNT(*) AS users FROM experiment_user_outcomes GROUP BY experiment_group, city")
    # Repeat rate cannot be derived by adding store/date aggregates: a customer
    # may appear in several of them. Precompute filter intersections at the
    # customer grain and publish only aggregate numerators/denominators. This
    # enables the whole launch period and individual full weeks without putting
    # customer IDs into the dashboard; arbitrary partial dates are unavailable.
    repeats = []
    for by_city in (False, True):
        for by_band in (False, True):
            for by_part in (False, True):
                for by_group in (False, True):
                    city = "city" if by_city else "'All'"
                    band = "CAST(hour_band_sort AS TEXT)" if by_band else "'All'"
                    part = "day_part" if by_part else "'All'"
                    group = "COALESCE(experiment_group,'unassigned')" if by_group else "'All'"
                    repeats.extend(sql_rows(con, f"""
                        WITH selected_orders AS (
                          SELECT 'All' AS period_key, customer_id, city, hour_band_sort, day_part, experiment_group
                          FROM analysis_orders WHERE since_launch=1
                          UNION ALL
                          SELECT week_start AS period_key, customer_id, city, hour_band_sort, day_part, experiment_group
                          FROM analysis_orders WHERE since_launch=1
                        ), customers AS (
                          SELECT period_key, {city} AS city_key, {band} AS band_key,
                                 {part} AS part_key, {group} AS group_key,
                                 customer_id, COUNT(*) AS order_count
                          FROM selected_orders
                          GROUP BY 1,2,3,4,5,6
                        )
                        SELECT period_key, city_key, band_key, part_key, group_key,
                               COUNT(*) AS customers, SUM(order_count>=2) AS repeat_customers
                        FROM customers GROUP BY 1,2,3,4,5
                    """))
    return {
        "launchDate": LAUNCH_DATE.isoformat(), "minDate": scalar(con, "SELECT MIN(local_date) FROM analysis_orders"),
        "maxDate": context["max_date"], "cities": CITY_ORDER, "rows": [dict(r) for r in rows],
        "storeNights": [dict(r) for r in nights], "assigned": [dict(r) for r in assigned],
        "repeatRollups": [dict(r) for r in repeats],
    }


def write_dashboard(con: sqlite3.Connection, context: dict) -> None:
    data = json.dumps(build_dashboard_data(con, context), separators=(",", ":"))
    # Standalone HTML: no network calls, packages, or data leave the local machine.
    page = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Zippto Night Owl — local dashboard</title>
<style>
:root{--ink:#182337;--muted:#667085;--panel:#fff;--bg:#f6f8fc;--accent:#4f46e5;--line:#e4e7ec;--good:#067647;--warn:#b54708}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 Inter,Segoe UI,Arial,sans-serif}.wrap{max-width:1500px;margin:auto;padding:26px}h1{margin:0;font-size:27px}h2{font-size:17px;margin:0 0 10px}p{color:var(--muted);margin:6px 0 16px}.filters,.cards,.grid{display:grid;gap:12px}.filters{grid-template-columns:repeat(5,minmax(135px,1fr));background:var(--panel);padding:15px;border:1px solid var(--line);border-radius:12px}.filters label{font-size:12px;color:var(--muted);font-weight:600}.filters input,.filters select{display:block;margin-top:4px;width:100%;padding:8px;border:1px solid #cbd5e1;border-radius:7px;background:white;color:var(--ink)}.cards{grid-template-columns:repeat(6,minmax(130px,1fr));margin:15px 0}.card,.section{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px}.card .label{font-size:12px;color:var(--muted);font-weight:600}.card .value{font-size:21px;font-weight:700;margin-top:4px}.card .sub{font-size:11px;color:var(--muted)}.grid{grid-template-columns:1.3fr 1fr;margin-top:12px}.section{overflow:auto}table{border-collapse:collapse;width:100%;font-size:12px}th,td{text-align:right;padding:7px;border-bottom:1px solid var(--line);white-space:nowrap}th{text-align:right;color:var(--muted);font-size:11px}th:first-child,td:first-child{text-align:left}.notice{background:#fffaeb;border:1px solid #fedf89;color:#7a2e0e;border-radius:8px;padding:9px;margin:12px 0;font-size:12px}.fine{font-size:11px;color:var(--muted)}@media(max-width:900px){.filters,.cards,.grid{grid-template-columns:1fr 1fr}.grid{display:block}.section{margin-top:12px}}@media(max-width:520px){.filters,.cards{grid-template-columns:1fr}}
</style></head><body><main class="wrap"><h1>Zippto Night Owl</h1><p>Local interactive analysis. Orders are cleaned, converted to IST, and linked to parent-order refunds. Default period begins at launch.</p>
<div class="filters"><label>City<select id="city"><option value="All">All cities</option></select></label><label>Start date<input id="start" type="date"></label><label>End date<input id="end" type="date"></label><label>Week starting (IST Monday)<select id="week"><option value="All">All weeks</option></select></label><label>Day part<select id="part"><option value="All">All</option><option value="night">Night (00:00–03:59)</option><option value="day">Day</option></select></label><label>Hour band (IST)<select id="band"><option value="All">All bands</option></select></label><label>Experiment group<select id="group"><option value="All">All assigned groups</option><option value="free_delivery">Free delivery</option><option value="control">Control</option></select></label></div>
<div id="notice"></div><div class="cards" id="cards"></div><div class="grid"><section class="section"><h2>Unit economics by city and hour band</h2><div id="unit"></div></section><section class="section"><h2>Store-night drill-down</h2><p class="fine">Order values follow all filters. Status describes all orders at the store-night; shared fixed costs are not assigned to an experiment group. Filters intersect.</p><div id="drill"></div></section></div><section style="margin-top:12px"><h2>Definitions</h2><p class="fine">Net revenue = 22% × (GMV − discount − linked refund) + delivery fee. Base margin = net revenue − rider cost − ₹7 packaging. Night CM also subtracts ₹2,300 for every enabled store-night from launch. Repeat rate is the share of customers with at least two matching orders among customers with at least one; for night repeat select the night band or day part. Repeat supports the full post-launch period or an individual full post-launch week; partial date selections show unavailable. Use this dashboard for exploration; the audited M1–M4 reports and SQL queries are in the same outputs folder.</p></section>
</main><script id="data" type="application/json">__DATA__</script><script>
const D=JSON.parse(document.getElementById('data').textContent),$=id=>document.getElementById(id);const inr=x=>'₹'+Number(x||0).toLocaleString('en-IN',{maximumFractionDigits:0}),pct=(x,d=1)=>(100*x).toFixed(d)+'%',num=(x,d=0)=>Number(x||0).toLocaleString('en-IN',{maximumFractionDigits:d});
D.cities.forEach(c=>$('city').insertAdjacentHTML('beforeend',`<option>${c}</option>`));[...new Set(D.rows.map(r=>r.week_start))].sort().forEach(w=>$('week').insertAdjacentHTML('beforeend',`<option value="${w}">${w}</option>`));[...new Map(D.rows.map(r=>[r.hour_band_sort,r.hour_band])).entries()].sort((a,b)=>a[0]-b[0]).forEach(([s,b])=>$('band').insertAdjacentHTML('beforeend',`<option value="${s}">${b}</option>`));$('start').min=D.minDate;$('end').min=D.minDate;$('start').max=D.maxDate;$('end').max=D.maxDate;$('start').value=D.launchDate;$('end').value=D.maxDate;
function weekOf(d){let x=new Date(d+'T00:00:00Z');x.setUTCDate(x.getUTCDate()-((x.getUTCDay()+6)%7));return x.toISOString().slice(0,10)}
function dateMatches(d){return d>=$('start').value&&d<=$('end').value&&($('week').value==='All'||weekOf(d)===$('week').value)}
function filt(r){return dateMatches(r.local_date)&&($('city').value==='All'||r.city===$('city').value)&&($('part').value==='All'||r.day_part===$('part').value)&&($('band').value==='All'||String(r.hour_band_sort)===$('band').value)&&($('group').value==='All'||r.experiment_group===$('group').value)}
function totals(rows){return rows.reduce((a,r)=>{for(const k of ['orders','gmv','discount','refunds','net_gmv','net_revenue','rider_cost','packaging_cost','base_margin','on_time'])a[k]+=+r[k]||0;return a},{orders:0,gmv:0,discount:0,refunds:0,net_gmv:0,net_revenue:0,rider_cost:0,packaging_cost:0,base_margin:0,on_time:0})}
const repeatByKey=new Map(D.repeatRollups.map(r=>[[r.period_key,r.city_key,r.band_key,r.part_key,r.group_key].join('|'),r]));
function repeatResult(){const w=$('week').value;let period;if(w==='All'){if($('start').value!==D.launchDate||$('end').value!==D.maxDate)return null;period='All'}else{const last=new Date(w+'T00:00:00Z');last.setUTCDate(last.getUTCDate()+6);const end=last.toISOString().slice(0,10);if(w<D.launchDate||$('start').value>w||$('end').value<end)return null;period=w}const key=[period,$('city').value,$('band').value,$('part').value,$('group').value].join('|');return repeatByKey.get(key)||{customers:0,repeat_customers:0}}
function render(){const rows=D.rows.filter(filt),t=totals(rows),city=$('city').value,part=$('part').value,band=$('band').value,group=$('group').value;const includeNight=(part==='All'||part==='night')&&(band==='All'||band==='1');const nights=includeNight?D.storeNights.filter(n=>dateMatches(n.local_date)&&(city==='All'||n.city===city)):[];let fixed=group==='All'?nights.reduce((a,n)=>a+(+n.store_cost),0):0,zero=nights.reduce((a,n)=>a+(+n.is_zero_order),0);const cm=t.base_margin-fixed,repeat=repeatResult();const note=group==='All'?`Fixed night-store cost included: ${inr(fixed)} across ${num(zero)} zero-order store-nights.`:`Group filter selected: showing direct margin before shared fixed night-store cost.`;$('notice').innerHTML=`<div class="notice">${note}</div>`;$('cards').innerHTML=[['Delivered orders',num(t.orders),'cleaned'],['Net GMV',inr(t.net_gmv),`refunds ${inr(t.refunds)}`],['AOV (GMV)',t.orders?inr(t.gmv/t.orders):'—',`on-time ${t.orders?pct(t.on_time/t.orders):'—'}`],['Repeat rate',repeat&&repeat.customers?pct(repeat.repeat_customers/repeat.customers):'—',repeat?`${num(repeat.repeat_customers)} repeat / ${num(repeat.customers)} customers`:'Unavailable for partial/custom dates'],['Net revenue',inr(t.net_revenue),'after linked refunds'],['Variable costs',inr(t.rider_cost+t.packaging_cost),'rider + packaging'],[group==='All'?'Contribution margin':'Direct margin',inr(cm),`${t.orders?inr(cm/t.orders):'—'}/order`]].map(x=>`<div class="card"><div class="label">${x[0]}</div><div class="value">${x[1]}</div><div class="sub">${x[2]}</div></div>`).join('');
const um={};for(const r of rows){const k=r.city+'|'+r.hour_band;if(!um[k])um[k]={city:r.city,band:r.hour_band,sort:+r.hour_band_sort,part:r.day_part,...totals([])};const a=um[k];for(const f of ['orders','gmv','refunds','net_revenue','rider_cost','packaging_cost','base_margin'])a[f]+=+r[f]||0}for(const n of nights){const k=n.city+'|Night (00:00–03:59)';if(!um[k])um[k]={city:n.city,band:'Night (00:00–03:59)',sort:1,part:'night',...totals([])};}for(const a of Object.values(um)){a.fixed=a.part==='night'&&group==='All'?nights.filter(n=>n.city===a.city).reduce((s,n)=>s+(+n.store_cost),0):0}$('unit').innerHTML='<table><thead><tr><th>City</th><th>Hour band</th><th>Orders</th><th>Net GMV</th><th>Net revenue</th><th>Variable cost</th><th>Night fixed</th><th>CM/order</th></tr></thead><tbody>'+Object.values(um).sort((a,b)=>a.city.localeCompare(b.city)||a.sort-b.sort).map(a=>`<tr><td>${a.city}</td><td>${a.band}</td><td>${num(a.orders)}</td><td>${inr(a.gmv-a.refunds)}</td><td>${inr(a.net_revenue)}</td><td>${inr(a.rider_cost+a.packaging_cost)}</td><td>${inr(a.fixed)}</td><td>${a.orders?inr((a.base_margin-a.fixed)/a.orders):'—'}</td></tr>`).join('')+'</tbody></table>';
const storeRows={};for(const r of rows.filter(r=>r.day_part==='night')){const k=r.local_date+'|'+r.store_id;if(!storeRows[k])storeRows[k]={orders:0,base_margin:0};storeRows[k].orders+=+r.orders;storeRows[k].base_margin+=+r.base_margin}const drill=nights;$('drill').innerHTML=drill.length?'<table><thead><tr><th>Date</th><th>City</th><th>Store</th><th>Selected orders</th><th>Selected base margin</th><th>Shared fixed cost</th><th>Store status (all groups)</th></tr></thead><tbody>'+drill.sort((a,b)=>a.local_date.localeCompare(b.local_date)||a.store_id.localeCompare(b.store_id)).map(n=>{const x=storeRows[n.local_date+'|'+n.store_id]||{orders:0,base_margin:0};return `<tr><td>${n.local_date}</td><td>${n.city}</td><td>${n.store_id}</td><td>${num(x.orders)}</td><td>${inr(x.base_margin)}</td><td>${inr(n.store_cost)}</td><td>${n.is_zero_order?'zero order':'active'}</td></tr>`}).join('')+'</tbody></table>':'<p>No store-nights match these date, city, day-part and hour-band filters.</p>';
}
document.querySelectorAll('select,input').forEach(e=>e.addEventListener('change',render));render();
</script></body></html>'''.replace("__DATA__", data)
    (OUT / "night_owl_dashboard.html").write_text(page, encoding="utf-8")


def write_m7() -> None:
    text = """# M7 — AI judgment, assumptions and limitations

## What the workflow decided from supplied rules

- It standardized the 13 supplied city spellings with an explicit mapping and checked the result against store-city prefixes/dimension values. No city was inferred from an external source.
- It treated timestamps ending in `Z` as UTC and converted them to IST. Unmarked timestamps are treated as IST because `source_system` identifies them as app records in this file; this is an assumption documented here, not an independently verified system contract.
- It defines night as `[00:00, 04:00)` IST, and applies launch at `2026-09-28 00:00:00` IST.
- It retained one row per `order_id`, preferring an app record and then the first raw row only to make the process deterministic. This does not resolve a business conflict: after timestamp and city normalization, repeated IDs had no remaining field conflict.
- It links refunds by removing the `-R` suffix and attributes them to the parent order’s city and order-time day/night. The supplied refund timestamp is therefore not used to decide the original order's night/day classification.
- It treats rider and packaging costs as per delivered order, and charges ₹2,300 to every enabled store-night in the observed post-launch range, including nights with no orders. Refunds reduce goods-margin revenue but do not reverse delivery fee because the refund rows contain zero delivery fee.

## What was not invented or claimed

- One AI-generated draft incorrectly described 23 November as an observed final delivered-order date. A database check showed that the 36 raw rows on that IST date were refunds and the final cleaned delivered-order date was 22 November; the statement was corrected before handoff.
- No person, rider, store operator, customer, or finance team was contacted. No human review or operational validation is claimed.
- The supplied files do not state the random-assignment procedure, eligibility/exposure rules, inventory availability, payment/refund timing, or whether all app timestamps are formally guaranteed IST. Randomisation checks are observed-balance diagnostics only.
- The data do not identify a causal allocation of shared store-night fixed cost to experiment arms. M4 therefore tests direct, user-linked margin and reports the shared programme cost separately; M2/M3 include it in total night CM.
- The final cleaned delivered order falls on 2026-11-22 IST. Later converted raw records are refund rows rather than delivered orders, so the store-night grid ends on 2026-11-22 and M4 consists of eight complete launch weeks.
- Results are descriptive for the provided dataset. Confidence intervals use large-sample approximations (and a customer-clustered delta method for ratios), not a pre-registered experiment analysis plan.

## Limitations to resolve before a production decision

1. Confirm timestamp semantics and the intended data extraction cut-off with the data owner.
2. Confirm whether refunded delivery fees, payment fees, picking costs, wastage, and incentive costs should enter contribution margin.
3. Obtain assignment/exposure logging and pre-specified primary outcomes before treating experiment p-values as decision-grade causal evidence.
4. Define how fixed store-night cost should be evaluated incrementally; average allocation is useful for profitability reporting but not a treatment-effect counterfactual.
"""
    (OUT / "M7_ai_judgment.md").write_text(text, encoding="utf-8")


def write_validation(con: sqlite3.Connection, context: dict, q: dict[str, list[sqlite3.Row]]) -> None:
    checks: list[tuple[str, bool, str]] = []
    raw = scalar(con, "SELECT COUNT(*) FROM staged_orders")
    dedup = scalar(con, "SELECT COUNT(*) FROM dedup_orders")
    checks.append(("Row reconciliation", raw == dedup + q["Q10"][0][0], f"{raw} = {dedup} + {q['Q10'][0][0]}"))
    semantic_conflicts = scalar(con, """
      WITH semantic_rows AS (
        SELECT DISTINCT order_id, base_order_id, customer_id, store_id, rider_id, city_clean,
          created_ist, status, gmv, discount, delivery_fee, promo_code, promised_minutes,
          delivered_minutes, is_test
        FROM staged_orders
      ), conflicts AS (
        SELECT order_id FROM semantic_rows GROUP BY order_id HAVING COUNT(*) > 1
      ) SELECT COUNT(*) FROM conflicts
    """)
    checks.append(("Duplicate semantic reconciliation", semantic_conflicts == 0, "Repeated order IDs have no remaining non-source conflict after IST/city normalization"))
    checks.append(("No unmapped order cities", scalar(con, "SELECT COUNT(*) FROM staged_orders WHERE city_clean IS NULL") == 0, "All raw city labels map to one of four canonical cities"))
    checks.append(("Store/city reconciliation", scalar(con, """SELECT COUNT(*) FROM staged_orders s JOIN dim_stores d ON d.store_id=s.store_id WHERE s.city_clean<>d.city_clean""") == 0, "Every order city matches its store city after mapping"))
    checks.append(("UTC conversion", scalar(con, "SELECT COUNT(*) FROM staged_orders WHERE is_utc=1 AND created_ist=created_at_raw") == 0, "UTC-stamped values changed to IST"))
    checks.append(("Delivered table is clean", scalar(con, "SELECT COUNT(*) FROM clean_delivered WHERE is_test=1 OR status<>'DELIVERED'") == 0, "Only non-test delivered rows remain"))
    checks.append(("Clean dimension coverage", scalar(con, """SELECT COUNT(*) FROM clean_delivered o LEFT JOIN dim_customers c ON c.customer_id=o.customer_id LEFT JOIN dim_stores s ON s.store_id=o.store_id WHERE c.customer_id IS NULL OR s.store_id IS NULL""") == 0, "Every cleaned order matches customer and store dimensions"))
    checks.append(("Negative refund / positive delivery separation", scalar(con, "SELECT COUNT(*) FROM dedup_orders WHERE status='REFUNDED' AND gmv>=0") == 0 and scalar(con, "SELECT COUNT(*) FROM clean_delivered WHERE gmv<0") == 0, "Refund rows are negative; cleaned delivered rows are non-negative"))
    checks.append(("Refund linkage", scalar(con, "SELECT COUNT(*) FROM linked_refunds") == scalar(con, "SELECT COUNT(*) FROM dedup_orders WHERE status='REFUNDED' AND is_test=0"), "Every non-test de-duplicated refund has a clean parent"))
    expected_grid = context["night_enabled_stores"] * ((datetime.strptime(context["max_date"], "%Y-%m-%d").date() - LAUNCH_DATE).days + 1)
    checks.append(("Store-night coverage", scalar(con, "SELECT COUNT(*) FROM night_store_nights") == expected_grid, f"{context['night_enabled_stores']} stores × observed nights = {expected_grid}"))
    store_cost = scalar(con, "SELECT SUM(store_cost) FROM night_store_nights")
    checks.append(("Store-cost reconciliation", abs(store_cost - expected_grid * 2300) < 0.01, f"{store_cost:.2f} = {expected_grid} × 2300"))
    m2_net = scalar(con, "SELECT SUM(net_gmv) FROM unit_economics_hour_city")
    base_net = scalar(con, "SELECT SUM(net_gmv) FROM analysis_orders WHERE since_launch=1")
    checks.append(("M2 net-GMV reconciliation", abs(m2_net-base_net) < 0.01, f"{m2_net:.2f} equals cleaned-order net GMV {base_net:.2f}"))
    q6_total = sum(r["contribution_margin_inr"] for r in q["Q6"])
    direct = scalar(con, "SELECT SUM(base_margin) FROM analysis_orders WHERE since_launch=1")
    checks.append(("CM reconciliation", abs(q6_total - (direct-store_cost)) < 0.02, f"Q6 total CM equals order base margin less all store-night cost"))
    if not all(ok for _, ok, _ in checks):
        failed = "; ".join(name for name, ok, _ in checks if not ok)
        raise AssertionError(f"Validation failed: {failed}")
    text = "# Validation and reconciliation\n\n" + table_md(["Test", "Status", "Evidence"], [[n, "PASS" if ok else "FAIL", e] for n, ok, e in checks])
    text += "\n\nThese tests run on every execution before the reports are finalized.\n"
    (OUT / "validation.md").write_text(text, encoding="utf-8")


def create_cfo_memo(m3: dict[str, object], m4: dict[str, object]) -> None:
    """Create a one-page DOCX using bundled python-docx when available."""
    memo_md = OUT / "CFO_memo.md"
    q6 = m3["q6"]
    q7 = m3["q7"]
    q12 = m3["q12"]
    ctl = q12["control"]
    free = q12["free_delivery"]
    night_cm = q6["night"]["contribution_margin_per_order_inr"]
    day_cm = q6["day"]["contribution_margin_per_order_inr"]
    lines = [
        "# CFO memo — Night Owl launch and free-delivery test",
        "",
        "**Period:** cleaned orders from 28 September 2026 IST through the final observed IST date. **Decision:** assess whether night free delivery should progress beyond the experiment.",
        "",
        f"**Bottom line.** Night delivery is materially less profitable than day delivery on a fully costed basis: {fmt_inr(night_cm,2)} contribution margin per night order versus {fmt_inr(day_cm,2)} in the day. This incorporates every enabled store-night, including zero-order nights. {q7[0]['city']} is the weakest night market at {fmt_inr(q7[0]['contribution_margin_per_night_order_inr'],2)} per night order.",
        "",
        f"**Demand response.** Free delivery generated {free['orders_per_assigned_user']:.4f} night orders per assigned user versus {ctl['orders_per_assigned_user']:.4f} for control, a {fmt_pct(free['lift_vs_control_pct']/100)} lift. The more complete outcome table, confidence intervals and weekly pattern are in M4; they should govern any read of significance rather than a point estimate alone.",
        "",
        f"**Economic read-through.** Direct customer-linked margin differs by {fmt_inr(m4['margin_user']['diff'],2)} per assigned user (95% CI {fmt_inr(m4['margin_user']['lo'],2)} to {fmt_inr(m4['margin_user']['hi'],2)}; p={fmt_p(m4['margin_user']['p'])}). The experiment comparison deliberately does not allocate the {fmt_inr(m4['total_fixed'])} shared night-store cost across arms, because the supplied data cannot establish which arm caused a store-night to operate.",
        "",
        "**Recommendation.** Do not treat free delivery as a blanket profitability win yet. Keep any continuation decision conditional on city-level unit economics, the complete weekly pattern, and a finance-approved incremental fixed-cost rule. Before scaling, confirm timestamp/extract cut-off, refund and delivery-fee treatment, and the assignment/exposure mechanism. The current data support an observed association, not a complete causal or incremental-cost case.",
        "",
        "Source: supplied local files; reproducible calculations in `run_analysis.py`, `outputs/queries.sql`, and M1–M4. INR throughout.",
    ]
    memo_md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        from docx import Document
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.enum.table import WD_TABLE_ALIGNMENT
        from docx.shared import Inches, Pt
        from docx.oxml.ns import qn
        doc = Document()
        section = doc.sections[0]
        section.top_margin = Inches(0.6); section.bottom_margin = Inches(0.6)
        section.left_margin = Inches(0.7); section.right_margin = Inches(0.7)
        styles = doc.styles
        styles['Normal'].font.name = 'Times New Roman'; styles['Normal']._element.rPr.rFonts.set(qn('w:eastAsia'), 'Times New Roman')
        styles['Normal'].font.size = Pt(10)
        styles['Normal'].paragraph_format.space_after = Pt(4)
        title = doc.add_paragraph(); title.style = doc.styles['Title']; title.alignment = WD_ALIGN_PARAGRAPH.LEFT
        title_run = title.add_run("CFO memo — Night Owl launch and free-delivery test")
        title_run.font.name = 'Times New Roman'; title_run.font.size = Pt(18); title_run.font.bold = True
        meta = doc.add_paragraph(); meta.add_run("Period: ").bold=True; meta.add_run("28 September 2026 IST through final observed date. ")
        meta.add_run("Decision: ").bold=True; meta.add_run("whether to progress free delivery beyond the test.")
        def p(label: str, body: str):
            para = doc.add_paragraph(); run = para.add_run(label); run.bold = True; para.add_run(body); return para
        p("Bottom line. ", f"Night delivery is materially less profitable than day delivery on a fully costed basis: {fmt_inr(night_cm,2)} per night order versus {fmt_inr(day_cm,2)} in the day. The result includes every enabled store-night, including zero-order nights. {q7[0]['city']} is weakest at {fmt_inr(q7[0]['contribution_margin_per_night_order_inr'],2)} per night order.")
        p("Demand response. ", f"Free delivery generated {free['orders_per_assigned_user']:.4f} night orders per assigned user versus {ctl['orders_per_assigned_user']:.4f} for control, a {fmt_pct(free['lift_vs_control_pct']/100)} lift. Read the complete M4 confidence intervals and weekly pattern, not the point estimate alone.")
        p("Economic read-through. ", f"Direct customer-linked margin differs by {fmt_inr(m4['margin_user']['diff'],2)} per assigned user (95% CI {fmt_inr(m4['margin_user']['lo'],2)} to {fmt_inr(m4['margin_user']['hi'],2)}; p={fmt_p(m4['margin_user']['p'])}). The {fmt_inr(m4['total_fixed'])} shared night-store cost is not allocated to treatment arms because this data cannot say which arm caused a store-night to operate.")
        p("Recommendation. ", "Do not treat free delivery as a blanket profitability win yet. Any continuation should be conditional on city unit economics, the complete weekly pattern, and a finance-approved incremental fixed-cost rule. Confirm the timestamp/extract cut-off, refund and delivery-fee treatment, and assignment/exposure mechanism before scaling.")
        source = doc.add_paragraph("Source: supplied local files; reproducible calculations in run_analysis.py, queries.sql and M1–M4. INR throughout.")
        source.runs[0].italic = True; source.runs[0].font.size = Pt(8.5)
        doc.save(OUT / "CFO_memo.docx")
    except ImportError:
        # Markdown memo remains a usable local deliverable if python-docx is unavailable.
        pass


def write_runbook() -> None:
    text = """# Zippto Night Owl — local run and walkthrough

## Run locally

1. Keep the supplied raw files in this folder unchanged.
2. Run `python run_analysis.py` from this folder. No package installation or network access is required for the analysis. For the styled DOCX memo, use the bundled Python runtime supplied with the workspace if your system Python lacks `python-docx`.
3. Open `outputs/validation.md` first; all reconciliation tests must show PASS. Run `python -m unittest -v test_analysis` for additional boundary tests.
4. Review `outputs/M1_data_quality.md`, `M2_unit_economics.md`, `M3_answers.md`, `M4_experiment.md`, and `M7_ai_judgment.md` in that order. Exact supporting SQL is in `outputs/queries.sql`; derived tables are in `outputs/night_owl_analysis.sqlite`.
5. Open `outputs/night_owl_dashboard.html` in a local browser. It is a self-contained, offline file: choose city, date range, week, day part, hour band and experiment group; review cards, city/hour economics, then the store-night drill-down. Filters intersect. The drill-down retains zero-order nights.
6. Read `outputs/CFO_memo.pdf`, the visually checked one-page print, and its source `CFO_memo.md`. To refresh the printable HTML after a rerun, run `python memo_print.py`; reprint and visually verify a fresh PDF if results change. DOCX pagination has not been visually verified.

## Method summary

- UTC `Z` timestamps are converted to IST before all night/launch logic. App timestamps without an offset are treated as IST.
- Duplicates are collapsed to one row per `order_id` after timestamp and city standardization. Tests and cancellations are excluded from delivered-order metrics.
- Refund IDs end in `-R`; they are linked to their retained parent order and reduce parent net GMV/revenue.
- Night is `[00:00,04:00)` IST. Costs follow the supplied cost sheet. Every night-enabled store is charged for every observed post-launch night, including zero-order nights.
- Rerunning replaces only derived output artifacts in `outputs/`; it never writes to the raw CSV/JSON inputs.

## Main artifacts

| Deliverable | File |
| --- | --- |
| M1 quality fixes and counts | `M1_data_quality.md` |
| M2 city/hour economics | `M2_unit_economics.md`, `M2_unit_economics.csv` |
| M3 answers and SQL | `M3_answers.md`, `queries.sql` |
| M4 experiment | `M4_experiment.md` |
| M5 offline dashboard | `night_owl_dashboard.html` |
| M6 CFO memo | `CFO_memo.pdf`, `CFO_memo_print.html`, `CFO_memo.docx`, `CFO_memo.md` |
| M7 AI judgment | `M7_ai_judgment.md` |
| Audit database and test log | `night_owl_analysis.sqlite`, `validation.md` |
"""
    (OUT / "RUNBOOK.md").write_text(text, encoding="utf-8")


def main() -> None:
    OUT.mkdir(exist_ok=True)
    # This is a derived, reproducible database. Raw CSV/JSON files are never opened for writing.
    if DB_PATH.exists():
        DB_PATH.unlink()
    with (ROOT / "cost_sheet.json").open(encoding="utf-8") as f:
        costs = json.load(f)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    try:
        create_schema(con)
        load_raw_data(con)
        context = build_analysis_tables(con, costs)
        con.commit()
        q = execute_question_queries(con)
        write_queries()
        write_validation(con, context, q)
        write_m1(con, context)
        write_m2(con)
        m3 = write_m3(con, q)
        m4 = write_m4(con)
        write_dashboard(con, context)
        write_m7()
        create_cfo_memo(m3, m4)
        write_runbook()
        con.commit()
    finally:
        con.close()
    print(f"Analysis complete. Open {OUT / 'RUNBOOK.md'}")


if __name__ == "__main__":
    main()
