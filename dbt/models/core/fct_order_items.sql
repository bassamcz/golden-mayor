-- One row per order item, every status kept: filtering is the mart's job.
-- Cost is the product's cost, as in the certified gross_margin.
-- Left join, so an item with an unknown product stays in and fails the not_null test on cost.
select
    i.order_item_id,
    i.order_id,
    i.user_id,
    i.product_id,
    i.status,
    i.created_at,
    i.sale_price,
    p.cost
from {{ ref('stg_order_items') }} i
left join {{ ref('stg_products') }} p using (product_id)
