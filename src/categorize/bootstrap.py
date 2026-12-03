"""Catálogo inicial de comercios frecuentes en España para evitar el arranque en frío.

Cuando la base de datos arranca vacía (sin ningún comercio confirmado por el
usuario), el clasificador basado en vecinos no tiene ejemplos de referencia y
envía el 100 % de los movimientos a la cola de revisión (Riesgo Sección 17).

Esta lista semilla opcional aporta ejemplos base muy comunes (supermercados,
suscripciones, suministros, transporte, restauración, farmacias, etc.) que
permiten categorizar automáticamente una parte importante desde la primera carga,
manteniendo siempre el control humano sobre cualquier comercio dudoso.
"""

# Cada tupla es: (nombre_normalizado, nombre_visible, categoria_existente)
BOOTSTRAP_MERCHANTS: tuple[tuple[str, str, str], ...] = (
    # Supermercado
    ("mercadona", "Mercadona", "Supermercado"),
    ("lidl", "Lidl", "Supermercado"),
    ("lidl supermercados", "Lidl Supermercados", "Supermercado"),
    ("carrefour", "Carrefour", "Supermercado"),
    ("carrefour express", "Carrefour Express", "Supermercado"),
    ("dia", "Dia", "Supermercado"),
    ("alcampo", "Alcampo", "Supermercado"),
    ("aldi", "Aldi", "Supermercado"),
    ("coviran", "Covirán", "Supermercado"),
    ("consum", "Consum", "Supermercado"),
    ("eroski", "Eroski", "Supermercado"),
    # Restauración
    ("cafeteria", "Cafetería", "Restauración"),
    ("restaurante", "Restaurante", "Restauración"),
    ("bar", "Bar", "Restauración"),
    ("mcdonalds", "McDonald's", "Restauración"),
    ("burger king", "Burger King", "Restauración"),
    ("telepizza", "Telepizza", "Restauración"),
    ("dominos pizza", "Domino's Pizza", "Restauración"),
    ("uber eats", "Uber Eats", "Restauración"),
    ("glovo", "Glovo", "Restauración"),
    ("just eat", "Just Eat", "Restauración"),
    ("starbucks", "Starbucks", "Restauración"),
    # Transporte
    ("repsol", "Repsol", "Transporte"),
    ("cepsa", "Cepsa", "Transporte"),
    ("bp", "BP", "Transporte"),
    ("shell", "Shell", "Transporte"),
    ("renfe", "Renfe", "Transporte"),
    ("alsa", "Alsa", "Transporte"),
    ("metro", "Metro", "Transporte"),
    ("uber", "Uber", "Transporte"),
    ("cabify", "Cabify", "Transporte"),
    ("parking", "Parking", "Transporte"),
    # Suscripciones
    ("spotify", "Spotify", "Suscripciones"),
    ("netflix", "Netflix", "Suscripciones"),
    ("netflix com", "Netflix", "Suscripciones"),
    ("amazon prime", "Amazon Prime", "Suscripciones"),
    ("disney plus", "Disney+", "Suscripciones"),
    ("hbo max", "HBO Max", "Suscripciones"),
    ("icloud", "iCloud", "Suscripciones"),
    ("google one", "Google One", "Suscripciones"),
    ("gimnasio", "Gimnasio", "Suscripciones"),
    # Vivienda
    ("alquiler", "Alquiler", "Vivienda"),
    ("endesa", "Endesa", "Vivienda"),
    ("iberdrola", "Iberdrola", "Vivienda"),
    ("naturgy", "Naturgy", "Vivienda"),
    ("digi", "Digi", "Vivienda"),
    ("movistar", "Movistar", "Vivienda"),
    ("vodafone", "Vodafone", "Vivienda"),
    ("orange", "Orange", "Vivienda"),
    # Salud
    ("farmacia", "Farmacia", "Salud"),
    ("clinica dental", "Clínica Dental", "Salud"),
    ("fisioterapia", "Fisioterapia", "Salud"),
    ("optica", "Óptica", "Salud"),
    # Compras
    ("amazon", "Amazon", "Compras"),
    ("amzn mktp", "Amazon Marketplace", "Compras"),
    ("zara", "Zara", "Compras"),
    ("pull and bear", "Pull&Bear", "Compras"),
    ("bershka", "Bershka", "Compras"),
    ("primark", "Primark", "Compras"),
    ("decathlon", "Decathlon", "Compras"),
    ("mediamarkt", "MediaMarkt", "Compras"),
    ("pc componentes", "PcComponentes", "Compras"),
    ("ikea", "IKEA", "Compras"),
    ("el corte ingles", "El Corte Inglés", "Compras"),
    # Ocio
    ("cines", "Cines", "Ocio"),
    ("steam", "Steam", "Ocio"),
    ("playstation", "PlayStation", "Ocio"),
    ("nintendo", "Nintendo", "Ocio"),
    # Educación
    ("papeleria", "Papelería", "Educación"),
    ("copisteria", "Copistería", "Educación"),
    ("udemy", "Udemy", "Educación"),
    ("coursera", "Coursera", "Educación"),
    ("universidad", "Universidad", "Educación"),
    # Ingresos y transferencias
    ("nomina", "Nómina", "Ingresos"),
    ("beca", "Beca", "Ingresos"),
    ("bizum", "Bizum", "Transferencias"),
)
