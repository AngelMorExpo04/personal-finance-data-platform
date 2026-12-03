{#
  Macro de dbt para usar exactamente el nombre de esquema configurado
  (`staging` y `marts`) sin añadir el prefijo por defecto `staging_marts`.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}
