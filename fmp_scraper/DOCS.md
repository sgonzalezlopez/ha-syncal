# Sincronizador Partidos Hockey 0.3.8

La aplicación funciona íntegramente en Home Assistant OS. Chromium se abre solo durante una extracción y se cierra al terminar; el panel permanece disponible por Ingress. No requiere Vercel, MongoDB ni un ordenador externo. MQTT es opcional, solo para publicar sensores nativos.

## Primer inicio

1. Inicia la app y abre su interfaz web desde Home Assistant.
2. En **Equipos**, pulsa **Actualizar catálogo FMP**. Se recorre la temporada actual mediante sus controles públicos; puede tardar varios minutos. Elige competición y equipo, ajusta el prefijo y guarda. La identidad usa temporada, liga e ID oficial, no solo el nombre. Si falla la carga, se conserva el catálogo anterior.
3. En **Configuración → Google Calendar**, introduce el ID del calendario y carga localmente el JSON de una cuenta de servicio de Google con permiso de escritura en ese calendario. Nunca subas el JSON a GitHub.
4. Si quieres Telegram, guarda el token del bot y el chat ID en su apartado. Las credenciales se guardan exclusivamente en la carpeta privada /data; la API del panel no las devuelve.
5. Pulsa **Simular ahora**: consulta Calendar y muestra altas, cambios y posibles conflictos, sin escribir.
6. Revisa el plan y confirma que no hay otro sincronizador activo sobre el mismo calendario. Solo después habilita escrituras si quieres altas/modificaciones reales. No existe una operación de borrado.
7. Activa la programación y el intervalo que prefieras. Por defecto está desactivada; puedes seguir simulando manualmente. El panel permanece activo; no se mantiene Chromium abierto entre sincronizaciones.

## Funciones

- Catálogo público navegable por temporada, competición y equipo con identificadores oficiales.
- La agenda oficial de competiciones complementa el calendario completo con las pistas de próximos encuentros. Se exige correspondencia única de liga, equipos local/visitante, fecha, fase (si consta) y hora; no modifica fechas, resultados ni elimina ubicaciones cuando falte información. Se conserva el calendario principal si falla la agenda y se registra la incidencia. La pista se envía al campo ubicación de Google Calendar y aparece en historial y Telegram.
- Calendario: resultados, eventos de día completo si falta hora, duración, aviso previo y color de pendiente.
- Conciliación con marcas FMP existentes y clave de encuentro compatible con el sincronizador anterior. Los duplicados y las correspondencias dudosas bloquean escrituras. No se toca la ubicación si no está publicada.
- Avisos independientes de suspensión/aplazamiento: se conservan en historial y, si el DOM publica un ID oficial de partido asociado al aviso y coincide de forma inequívoca, solo ese encuentro queda en revisión y su evento existente puede marcarse con el aviso oficial, sin alterar su fecha ni hora. Si la publicación deja de contener el aviso y el partido vuelve a tener fecha válida, se restaura su estado normal. Si el aviso es genérico y no identifica ningún partido, solo se protegen los partidos seguidos sin resultado completo de su liga, fase y jornada; los partidos con marcador publicado no quedan bloqueados. Un aviso con ID explícito pero contradictorio sigue requiriendo revisión. Las demás altas y modificaciones seguras pueden aplicarse; los conflictos de identidad siguen bloqueando todo el plan. El historial y Telegram indican los partidos retenidos. La simulación sigue disponible.
- Intervalo de 1 a 168 horas (los valores previos en minutos se conservan), reintentos de lectura configurables (máximo cinco) y espera de cinco minutos como mínimo. No se reintenta un bloqueo ni una escritura incierta; tras una escritura fallida se desactiva programación y escritura.
- Telegram: campos realmente modificados, horas locales, ubicaciones antes/después, nuevos avisos y errores; se divide el resumen en varios mensajes si hace falta. Los avisos ya notificados no se repiten en modo cambios.
- Historial de 100 ejecuciones, registro intermedio, recuentos, detalle por campo de cambios previstos/aplicados, estado de fiabilidad y próxima sincronización. Se persiste la próxima ejecución para recuperar la programación tras reiniciar. Si un reinicio interrumpe una escritura, se pausan programación y escrituras hasta revisar Calendar.
- El panel intenta leer las variables CSS del tema activo de Home Assistant sin cambiarlo; si el aislamiento de Ingress lo impide, utiliza el tema claro/oscuro del sistema.

## Seguridad y pruebas

Ingress acepta únicamente conexiones del proxy de Home Assistant y las mutaciones requieren un token CSRF. Configuración, historial y secretos no se publican en GitHub. La exportación de partidos se guarda en la carpeta de configuración de la app; no contiene credenciales.

No se habilitan escrituras ni programación por defecto. El servicio tiene arranque automático recomendado, sin abrir Chromium hasta que haya una sincronización. Conserva el slug fmp_scraper para mantener los datos al cambiar de nombre. Se requiere validación real en la Raspberry Pi del catálogo, tema, lectura de Calendar y Telegram antes de poner en producción. La versión anterior utilizaba nombres de equipo globales: selecciona nuevamente los equipos desde el catálogo oficial para evitar migraciones ambiguas.

La carga del catálogo espera las opciones válidas del selector antes de leer la selección. Si el portal no selecciona ninguna, elige explícitamente la temporada publicada más reciente.


Al marcar un equipo, el prefijo se propone según su competición (por ejemplo, 🏒 Jun: o 🏒 2 Aut.:). Es editable y los prefijos guardados no se sobrescriben. El panel lista los equipos seguidos con liga y prefijo.


## Supervisión y mantenimiento (0.3.8)

- Cada minuto, independientemente de la programación, se comprueba la última sincronización real correcta (incluida una parcial con partidos aislados en revisión, sin error). Las simulaciones y el catálogo no reinician el contador. Si aún no hay ninguna correcta, se cuenta desde el primer arranque de esta versión. Tras 24 horas se envía un único aviso Telegram por periodo de inactividad; si falla, se reintenta cada 15 minutos. Respeta las notificaciones desactivadas y el ajuste específico de alerta. El estado se conserva tras reiniciar. Si la app está parada, no puede enviar avisos hasta que vuelva a arrancar.
- Limpieza al iniciar y cada día sin una ejecución activa: elimina solo carpetas de diagnósticos reconocidas, anteriores al periodo de retención (30 días por defecto) o que excedan las 100 más recientes. Siempre conserva el diagnóstico más reciente. No toca historial, credenciales, configuración, catálogo ni calendario.
- Con Mosquitto y la integración MQTT activos, se descubre automáticamente el dispositivo Hockey Sync, con sensores nativos de estado, última sincronización correcta, próxima, horas sin sincronizar, partidos seguidos, cambios, duración, resultado y limpieza, y sensores binarios de ejecución, programación y problema de inactividad. Los ID empiezan por hockey_sync_; disponibilidad MQTT con Last Will y caducidad de 180 segundos. No transmite credenciales ni datos de los partidos. La falta de MQTT no impide las sincronizaciones.
