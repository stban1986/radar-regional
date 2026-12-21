# Radar Regional Chile

Lee los feeds RSS de ~180 portales regionales (portales.csv), guarda las noticias en SQLite y genera una web y un borrador de guion.

## Uso local
    pip install -r requirements.txt
    python rss_reader.py update            # primera vez: descubre feeds (tarda unos minutos)
    python rss_reader.py export            # crea docs/data.json
    python rss_reader.py guion --dias 7    # borrador de guion en markdown
    python -m http.server -d docs 8000     # ver la web en http://localhost:8000

## Automático y gratis (GitHub)
1. Sube esta carpeta a un repositorio nuevo.
2. Settings > Pages: publica desde la rama main, carpeta /docs.
3. El workflow actualizar.yml corre cada 3 horas y actualiza la web.

## Notas
- Los portales sin feed se reintentan cada 14 días. Revisa cuántos quedan con `update`.
- Para agregar o quitar portales, edita portales.csv.
- Las noticias son de sus medios: la web enlaza a la fuente; cita siempre el portal en tu video.
