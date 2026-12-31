-- Returns every month, department and category where the mart and the certified SQL in metrics.yaml disagree.
{%- set by_grain = "strftime(oi.created_at, '%Y-%m') as month, p.department as department, p.category as category, " %}

with certified as (
    {%- for metric in ['revenue', 'items_sold', 'gross_margin', 'return_rate'] %}
    select '{{ metric }}' as metric, * from ( {{ certified_metric(metric, by_grain, 'group by 1, 2, 3') }} )
    {{ 'union all' if not loop.last }}
    {%- endfor %}
),

-- The mart also has rows where nothing was sold. The certified SQL has no row for those, so they are left out here.
mart as (
    select 'revenue' as metric, month, department, category, revenue as value
    from {{ ref('mart_sales_monthly') }} where items_sold > 0
    union all
    select 'items_sold', month, department, category, items_sold
    from {{ ref('mart_sales_monthly') }} where items_sold > 0
    union all
    select 'gross_margin', month, department, category, 100 * (revenue - sold_cost) / revenue
    from {{ ref('mart_sales_monthly') }} where items_sold > 0
    union all
    select 'return_rate', month, department, category, 100.0 * returned_items / not_cancelled_items
    from {{ ref('mart_sales_monthly') }} where not_cancelled_items > 0
)

select metric, month, department, category, c.value as certified, m.value as mart
from certified c
full join mart m using (metric, month, department, category)
where c.value is null
    or m.value is null
    -- the certified SQL rounds money to cents and rates to one decimal
    or abs(c.value - m.value) > case when metric in ('gross_margin', 'return_rate') then 0.0501 else 0.0051 end

union all
-- two empty sides would agree on everything
select 'nothing to compare', null, null, null, null, null
where not exists (select 1 from certified)
