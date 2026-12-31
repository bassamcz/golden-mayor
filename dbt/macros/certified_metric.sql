{#- The certified SQL of one metric, read from ../metrics.yaml and run on the raw tables, unchanged.
    dimensions: e.g. "p.category as category, "   group_by: e.g. "group by 1" -#}
{% macro certified_metric(name, dimensions='', group_by='') %}
    {%- set sql = 'select null as value' -%}
    {%- if execute -%}
        {%- set text = run_query("select content from read_text('../metrics.yaml')").columns[0].values()[0] -%}
        {%- set found = fromyaml(text)['metrics'] | selectattr('name', 'equalto', name) | list -%}
        {%- if not found -%}{{ exceptions.raise_compiler_error('metrics.yaml has no metric ' ~ name) }}{%- endif -%}
        {%- set sql = found[0]['sql'] | replace('{dimensions}', dimensions) | replace('{filters}', '') | replace('{group_by}', group_by) -%}
    {%- endif -%}
    with
    {% for table in ['order_items', 'orders', 'products', 'users', 'distribution_centers'] -%}
        {{ table }} as (select * from {{ source('raw', table) }}){{ ',' if not loop.last }}
    {% endfor -%}
    {{ sql }}
{% endmacro %}
