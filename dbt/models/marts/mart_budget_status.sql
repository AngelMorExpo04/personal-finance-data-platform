-- =============================================================================
-- Mart: mart_budget_status
-- =============================================================================
-- Cruza los presupuestos mensuales activos (`app.budgets`) con el gasto mensual
-- real de cada categoría, generando alertas cuando se supera `alert_threshold`
-- (por defecto 80 %) o se excede el límite mensual (100 %).
-- =============================================================================

with active_budgets as (
    select
        b.id as budget_id,
        b.category_id,
        c.name as category_name,
        b.monthly_limit,
        b.alert_threshold
    from {{ source('app', 'budgets') }} b
    join {{ source('app', 'categories') }} c on c.id = b.category_id
    where b.active = true
),

monthly_spend as (
    select
        month_start,
        category_name,
        total_spent
    from {{ ref('mart_monthly_category_spend') }}
),

months as (
    select distinct month_start from monthly_spend
)

select
    md5(m.month_start::text || '|' || b.category_name) as budget_month_key,
    m.month_start,
    b.category_id,
    b.category_name,
    b.monthly_limit,
    b.alert_threshold,
    coalesce(s.total_spent, 0::numeric(12, 2)) as spent_amount,
    (b.monthly_limit - coalesce(s.total_spent, 0::numeric(12, 2)))::numeric(12, 2) as remaining_amount,
    round((coalesce(s.total_spent, 0) / b.monthly_limit) * 100.0, 1) as pct_used,
    case
        when coalesce(s.total_spent, 0) > b.monthly_limit then 'exceeded'
        when (coalesce(s.total_spent, 0) / b.monthly_limit) >= b.alert_threshold then 'warning'
        else 'ok'
    end as alert_status
from months m
cross join active_budgets b
left join monthly_spend s
    on s.month_start = m.month_start
   and s.category_name = b.category_name
order by m.month_start desc, pct_used desc
