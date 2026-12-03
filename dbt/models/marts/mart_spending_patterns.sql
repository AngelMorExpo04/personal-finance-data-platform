-- =============================================================================
-- Mart: mart_spending_patterns
-- =============================================================================
-- Analiza hábitos de gasto por día de la semana (lunes..domingo) y por época
-- del curso (exámenes, vacaciones, periodo lectivo).
-- =============================================================================

with expenses as (
    select
        day_of_week_num,
        day_of_week_name,
        academic_period,
        expense_amount
    from {{ ref('stg_transactions') }}
    where movement_type = 'expense'
)

select
    md5(academic_period || '|' || day_of_week_num::text) as pattern_key,
    academic_period,
    day_of_week_num,
    day_of_week_name,
    count(*)::int as transaction_count,
    sum(expense_amount)::numeric(12, 2) as total_spent,
    round(avg(expense_amount)::numeric, 2) as avg_ticket
from expenses
group by 1, 2, 3, 4
order by academic_period, day_of_week_num
