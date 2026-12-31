select id as distribution_center_id, name as distribution_center_name
from {{ source('raw', 'distribution_centers') }}
