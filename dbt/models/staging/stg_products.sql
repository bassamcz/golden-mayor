select id as product_id, name as product_name, category, brand, department, cost, retail_price, distribution_center_id
from {{ source('raw', 'products') }}
