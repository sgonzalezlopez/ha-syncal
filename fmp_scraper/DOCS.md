# FMP Scraper 0.2.4

Extracción local de calendarios públicos FMP mediante Chromium y Selenium. Al pulsar **Iniciar**, realiza una única ejecución, procesa las ligas configuradas, guarda el informe y termina. No hay temporizador, reintentos, ni servidor web. Mantén desactivados el arranque automático y watchdog.

## Configuración

- `url`: URL HTTPS de la liga oficial, con parámetro numérico `liga`.
- `additional_urls`: lista de otras ligas a procesar en la misma ejecución.
- `teams`: nombres oficiales exactos de los equipos a destacar en el informe y los registros. La extracción incluye igualmente todos los partidos de las ligas.

La antigua opción de intervalo ya no se usa.

## Resultado

Los registros de la app muestran el identificador de ejecución, inicio y progreso por liga, apertura del navegador, navegación, espera, validación, recuentos, cierre del navegador y guardado. La última traza es `FIN_DIAGNOSTICO` con estado, duración, ligas y partidos. Los partidos de equipos seguidos tienen trazas `PARTIDO`.

El archivo persistente `fmp-result.json` está en la carpeta de configuración propia de la app (montada como `/config` dentro del contenedor). Puede consultarse aun con la app detenida mediante una herramienta de acceso a esa carpeta. La copia privada y el contenido bruto de cada liga se guardan en `/data/diagnostics/<run_id>/`.

No se exportan descansos como partidos reales. Las fechas u horas ausentes y resultados no publicados se mantienen nulos. Los identificadores oficiales no disponibles se dejan vacíos. Un error o bloqueo detiene la extracción sin reintentar; el resultado parcial queda marcado como error. Esta versión no escribe en SynCal ni en Google Calendar.

La estructura del calendario se contrastó con datos reales de la liga 4826. Se requiere comprobación en HAOS de la navegación y de otras ligas.

Los avisos de suspensión, aplazamiento o cancelación publicados como filas independientes se conservan en `notices` y se registran como `AVISO`. Se indica la jornada y la posición en el grupo; no se atribuyen automáticamente a un partido hasta confirmar la asociación. No se inventan marcadores.
