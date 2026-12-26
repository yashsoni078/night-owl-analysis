-- Supporting SQL queries for outputs/night_owl_analysis.sqlite
-- Run after run_analysis.py. Queries are numbered to match M3_answers.md.

-- Q1: cleaned delivered orders, all available data
SELECT COUNT(*) AS cleaned_delivered_orders
FROM analysis_orders;

-- Q2: net GMV by city since launch; refund amounts are linked to the parent order
SELECT city, ROUND(SUM(net_gmv),2) AS net_gmv_inr
FROM analysis_orders
WHERE since_launch=1
GROUP BY city
ORDER BY net_gmv_inr DESC;

-- Q3: night share uses 00:00 <= IST time < 04:00
SELECT 100.0 * SUM(CASE WHEN day_part='night' THEN 1 ELSE 0 END) / COUNT(*) AS night_order_share_pct
FROM analysis_orders
WHERE since_launch=1;

-- Q4: delivered-order GMV AOV, before refund adjustment as requested (GMV)
SELECT day_part, ROUND(AVG(gmv),2) AS average_order_value_inr
FROM analysis_orders
WHERE since_launch=1
GROUP BY day_part
ORDER BY CASE day_part WHEN 'night' THEN 1 ELSE 2 END;

-- Q5: on-time means delivered_minutes <= promised_minutes
SELECT day_part, 100.0 * AVG(on_time) AS on_time_pct
FROM analysis_orders
WHERE since_launch=1
GROUP BY day_part
ORDER BY CASE day_part WHEN 'night' THEN 1 ELSE 2 END;

-- Q6: CM includes all night-enabled store-nights, including zero-order nights
WITH orders AS (
  SELECT day_part, COUNT(*) AS orders, SUM(base_margin) AS base_margin
  FROM analysis_orders WHERE since_launch=1 GROUP BY day_part
), night_fixed AS (SELECT SUM(store_cost) AS cost FROM night_store_nights)
SELECT o.day_part, o.orders,
  ROUND(o.base_margin - CASE WHEN o.day_part='night' THEN (SELECT cost FROM night_fixed) ELSE 0 END,2) AS contribution_margin_inr,
  ROUND((o.base_margin - CASE WHEN o.day_part='night' THEN (SELECT cost FROM night_fixed) ELSE 0 END) / o.orders,2) AS contribution_margin_per_order_inr
FROM orders o
ORDER BY CASE o.day_part WHEN 'night' THEN 1 ELSE 2 END;

-- Q7: city night CM/order also charges each city's full enabled-store-night cost
WITH orders AS (
  SELECT city, COUNT(*) AS orders, SUM(base_margin) AS base_margin
  FROM analysis_orders WHERE since_launch=1 AND day_part='night' GROUP BY city
), fixed AS (SELECT city, SUM(store_cost) AS store_cost FROM night_store_nights GROUP BY city)
SELECT o.city, ROUND((o.base_margin-f.store_cost)/o.orders,2) AS contribution_margin_per_night_order_inr
FROM orders o JOIN fixed f ON f.city=o.city
ORDER BY contribution_margin_per_night_order_inr ASC;

-- Q8: customer repeat rate among customers with at least one night delivered order
WITH customer_night_orders AS (
  SELECT customer_id, COUNT(*) AS night_orders
  FROM analysis_orders WHERE since_launch=1 AND day_part='night' GROUP BY customer_id
)
SELECT 100.0 * SUM(CASE WHEN night_orders>=2 THEN 1 ELSE 0 END)/COUNT(*) AS night_repeat_rate_pct
FROM customer_night_orders;

-- Q9: refunds are assigned to the parent order's IST day/night and amount is positive here
SELECT day_part, 100.0 * SUM(refund_amount)/SUM(gmv) AS refund_rate_pct
FROM analysis_orders
WHERE since_launch=1
GROUP BY day_part
ORDER BY CASE day_part WHEN 'night' THEN 1 ELSE 2 END;

-- Q10: one retained row per raw order_id, including refund IDs with -R suffix
SELECT (SELECT COUNT(*) FROM staged_orders) - (SELECT COUNT(*) FROM dedup_orders) AS duplicate_rows_removed;

-- Q11: raw records stamped with UTC ISO suffix Z
SELECT COUNT(*) AS utc_stamped_raw_rows
FROM staged_orders WHERE is_utc=1;

-- Q12: all assigned users are denominators, so zero-order users remain in the result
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
FROM group_rates ORDER BY experiment_group;
