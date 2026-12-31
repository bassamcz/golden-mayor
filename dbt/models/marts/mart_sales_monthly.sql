-- One row per month, department and category. Sums and counts only, unrounded, so ratios can be rebuilt at any level:
-- gross margin = (revenue - sold_cost) / revenue, return rate = returned_items / not_cancelled_items.
-- Needs from fct_order_items: product_id, status, created_at, sale_price, cost.
select
    strftime(f.created_at, '%Y-%m') as month,
    p.department,
    p.category,
    coalesce(sum(f.sale_price) filter (where f.status not in ('Cancelled', 'Returned')), 0) as revenue,
    count(*) filter (where f.status not in ('Cancelled', 'Returned')) as items_sold,
    coalesce(sum(f.cost) filter (where f.status not in ('Cancelled', 'Returned')), 0) as sold_cost,
    count(*) filter (where f.status = 'Returned') as returned_items,
    count(*) filter (where f.status <> 'Cancelled') as not_cancelled_items
from {{ ref('fct_order_items') }} f
join {{ ref('dim_products') }} p using (product_id)
group by all
