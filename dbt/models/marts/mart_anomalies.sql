-- =============================================================================
-- Mart: mart_anomalies
-- =============================================================================
-- Detección de gastos anómalos por categoría combinando dos criterios clásicos:
--   1. Z-score >= 2,0 sobre el histórico de la categoría.
--   2. Rango intercuartílico (IQR): importe > Q3 + 1,5 * (Q3 - Q1).
-- Solo se evalúan categorías con al menos 4 gastos para evitar falsos positivos.
-- =============================================================================

with expenses as (
    select
        raw_transaction_id,
        transaction_date,
        month_start,
        merchant_name,
        category_name,
        expense_amount
    from {{ ref('stg_transactions') }}
    where movement_type = 'expense'
),

cat_stats as (
    select
        category_name,
        count(*) as n_obs,
        avg(expense_amount) as mean_amount,
        stddev_samp(expense_amount) as std_amount,
        percentile_cont(0.25) within group (order by expense_amount) as q1,
        percentile_cont(0.75) within group (order by expense_amount) as q3
    from expenses
    group by category_name
    having count(*) >= 4
),

scored as (
    select
        e.raw_transaction_id,
        e.transaction_date,
        e.month_start,
        e.merchant_name,
        e.category_name,
        e.expense_amount,
        round(s.mean_amount::numeric, 2) as category_mean,
        case
            when s.std_amount is not null and s.std_amount > 0
            then round(((e.expense_amount - s.mean_amount) / s.std_amount)::numeric, 2)
            else 0::numeric
        end as z_score,
        round((s.q3 + 1.5 * (s.q3 - s.q1))::numeric, 2) as iqr_upper_fence
    from expenses e
    join cat_stats s on s.category_name = e.category_name
)

select
    raw_transaction_id,
    transaction_date,
    month_start,
    merchant_name,
    category_name,
    expense_amount,
    category_mean,
    z_score,
    iqr_upper_fence,
    case
        when z_score >= 2.0 and expense_amount > iqr_upper_fence then 'both'
        when z_score >= 2.0 then 'z_score'
        else 'iqr'
    end as anomaly_reason
from scored
where z_score >= 2.0
   or expense_amount > iqr_upper_fence
order by transaction_date desc, z_score desc
