-- =============================================================================
-- Modelo staging: stg_transactions
-- =============================================================================
-- Une los movimientos brutos (`raw.transactions`) con su enriquecimiento en
-- `app.transactions`, `app.merchants` y `app.categories`.
-- Añade atributos temporales útiles para el análisis: mes, día de la semana y
-- época del curso académico (exámenes, vacaciones o periodo lectivo).
-- =============================================================================

with raw_tx as (
    select
        id as raw_transaction_id,
        transaction_hash,
        transaction_date,
        raw_description,
        normalized_description,
        amount,
        balance,
        source_file,
        bank_parser
    from {{ source('raw', 'transactions') }}
),

app_tx as (
    select
        id as app_transaction_id,
        raw_transaction_id,
        merchant_id,
        category_id,
        category_source,
        confidence,
        status
    from {{ source('app', 'transactions') }}
),

merchants as (
    select
        id as merchant_id,
        normalized_name,
        display_name
    from {{ source('app', 'merchants') }}
),

categories as (
    select
        id as category_id,
        name as category_name
    from {{ source('app', 'categories') }}
)

select
    r.raw_transaction_id,
    a.app_transaction_id,
    r.transaction_hash,
    r.transaction_date,
    date_trunc('month', r.transaction_date)::date as month_start,
    extract(isodow from r.transaction_date)::int as day_of_week_num,
    case extract(isodow from r.transaction_date)::int
        when 1 then 'Lunes'
        when 2 then 'Martes'
        when 3 then 'Miércoles'
        when 4 then 'Jueves'
        when 5 then 'Viernes'
        when 6 then 'Sábado'
        when 7 then 'Domingo'
    end as day_of_week_name,
    -- Época del curso universitario para detectar cambios de hábito (Sección 9)
    case
        when extract(month from r.transaction_date)::int in (1, 5, 6) then 'examenes'
        when extract(month from r.transaction_date)::int in (7, 8, 12) then 'vacaciones'
        else 'lectivo'
    end as academic_period,
    r.raw_description,
    coalesce(m.normalized_name, r.normalized_description) as merchant_name,
    coalesce(c.category_name, 'Sin categorizar') as category_name,
    a.category_id,
    coalesce(a.status, 'pending') as categorization_status,
    a.category_source,
    a.confidence,
    r.amount,
    case when r.amount < 0 then abs(r.amount) else 0::numeric(12, 2) end as expense_amount,
    case when r.amount > 0 then r.amount else 0::numeric(12, 2) end as income_amount,
    case when r.amount < 0 then 'expense' else 'income' end as movement_type,
    r.balance,
    r.source_file
from raw_tx r
left join app_tx a on a.raw_transaction_id = r.raw_transaction_id
left join merchants m on m.merchant_id = a.merchant_id
left join categories c on c.category_id = a.category_id
