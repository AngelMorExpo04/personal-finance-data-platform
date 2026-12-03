-- =============================================================================
-- Mart: mart_monthly_cashflow
-- =============================================================================
-- Calcula para cada mes los ingresos totales, gastos totales, el ahorro neto
-- (`total_income - total_spent`), la tasa de ahorro (%) y el ahorro acumulado.
-- =============================================================================

with monthly as (
    select
        month_start,
        coalesce(sum(income_amount), 0)::numeric(12, 2) as total_income,
        coalesce(sum(expense_amount), 0)::numeric(12, 2) as total_spent,
        count(*)::int as transaction_count
    from {{ ref('stg_transactions') }}
    group by 1
)

select
    month_start,
    total_income,
    total_spent,
    (total_income - total_spent)::numeric(12, 2) as net_savings,
    case
        when total_income > 0
        then round(((total_income - total_spent) / total_income) * 100.0, 1)
        else null
    end as savings_rate_pct,
    sum(total_income - total_spent) over (
        order by month_start
        rows between unbounded preceding and current row
    )::numeric(12, 2) as cumulative_savings,
    transaction_count
from monthly
order by month_start desc
