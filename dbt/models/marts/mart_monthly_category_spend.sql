-- =============================================================================
-- Mart: mart_monthly_category_spend
-- =============================================================================
-- Gasto mensual por categoría con comparativa respecto al mes anterior (LAG) y
-- respecto a la media histórica de esa categoría.
-- =============================================================================

with monthly as (
    select
        month_start,
        category_name,
        sum(expense_amount)::numeric(12, 2) as total_spent,
        count(*)::int as transaction_count,
        avg(expense_amount)::numeric(12, 2) as avg_ticket
    from {{ ref('stg_transactions') }}
    where movement_type = 'expense'
    group by 1, 2
),

with_comparisons as (
    select
        month_start,
        category_name,
        total_spent,
        transaction_count,
        avg_ticket,
        lag(total_spent) over (
            partition by category_name
            order by month_start
        ) as prev_month_spent,
        avg(total_spent) over (
            partition by category_name
        )::numeric(12, 2) as historical_avg_spent
    from monthly
)

select
    md5(month_start::text || '|' || category_name) as spend_key,
    month_start,
    category_name,
    total_spent,
    transaction_count,
    avg_ticket,
    prev_month_spent,
    case
        when prev_month_spent is null or prev_month_spent = 0 then null
        else round(((total_spent - prev_month_spent) / prev_month_spent) * 100.0, 2)
    end as mom_change_pct,
    historical_avg_spent,
    case
        when historical_avg_spent is null or historical_avg_spent = 0 then null
        else round(((total_spent - historical_avg_spent) / historical_avg_spent) * 100.0, 2)
    end as vs_avg_pct
from with_comparisons
order by month_start desc, total_spent desc
