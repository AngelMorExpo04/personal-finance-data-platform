-- =============================================================================
-- Mart: mart_subscriptions
-- =============================================================================
-- Detección automática de suscripciones y pagos recurrentes mensuales:
-- identifica comercios con >= 2 cargos, importe estable (desviación relativa
-- <= 10 %) y periodicidad aproximada mensual (intervalo medio entre 25 y 35 días).
-- =============================================================================

with expenses as (
    select
        merchant_name,
        category_name,
        transaction_date,
        expense_amount,
        lag(transaction_date) over (
            partition by merchant_name
            order by transaction_date
        ) as prev_charge_date
    from {{ ref('stg_transactions') }}
    where movement_type = 'expense'
),

intervals as (
    select
        merchant_name,
        max(category_name) as category_name,
        count(*)::int as charge_count,
        avg(expense_amount)::numeric(12, 2) as avg_amount,
        coalesce(stddev_pop(expense_amount), 0)::numeric(12, 2) as stddev_amount,
        avg((transaction_date - prev_charge_date))::numeric(8, 2) as avg_days_between_charges,
        min(transaction_date) as first_charge_date,
        max(transaction_date) as last_charge_date
    from expenses
    group by merchant_name
)

select
    merchant_name,
    category_name,
    charge_count,
    avg_amount,
    stddev_amount,
    avg_days_between_charges,
    first_charge_date,
    last_charge_date,
    (last_charge_date + round(avg_days_between_charges)::int) as estimated_next_charge_date,
    round(avg_amount * 12, 2) as estimated_annual_cost
from intervals
where charge_count >= 2
  and avg_days_between_charges between 25 and 35
  and (avg_amount > 0 and (stddev_amount / avg_amount) <= 0.10)
order by estimated_annual_cost desc
