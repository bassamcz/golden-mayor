-- names, emails and addresses stay in the raw table
select id as user_id, country, state, gender, age, traffic_source, created_at as signed_up_at
from {{ source('raw', 'users') }}
