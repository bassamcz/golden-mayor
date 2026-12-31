select p.*, d.distribution_center_name
from {{ ref('stg_products') }} p
left join {{ ref('stg_distribution_centers') }} d using (distribution_center_id)
