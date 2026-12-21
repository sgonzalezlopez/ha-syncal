# SynCal local (FMP Scraper) 0.3.4

La aplicación funciona íntegramente en Home Assistant OS. Chromium se abre solo durante una extracción y se cierra al terminar; el panel permanece disponible por Ingress. No requiere Vercel, MongoDB, MQTT ni un ordenador externo.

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
- Avisos independientes de suspensión/aplazamiento: se conservan en historial y, si el DOM publica un ID oficial de partido asociado al aviso y coincide de forma inequívoca, solo ese encuentro queda en revisión. Si no, se protegen los partidos seguidos de su liga, fase y jornada. Las demás altas y modificaciones seguras pueden aplicarse; los conflictos de identidad siguen bloqueando todo el plan. El historial y Telegram indican los partidos retenidos. La simulación sigue disponible.
- Intervalo desde 60 minutos, reintentos de lectura configurables (máximo cinco) y espera de cinco minutos como mínimo. No se reintenta un bloqueo ni una escritura incierta; tras una escritura fallida se desactiva programación y escritura.
- Telegram: cambios realmente aplicados (antes/después), errores o todos los estados según configuración.
- Historial de 100 ejecuciones, registro intermedio, recuentos, cambios previstos/aplicados y próxima sincronización.
- El panel intenta leer las variables CSS del tema activo de Home Assistant sin cambiarlo; si el aislamiento de Ingress lo impide, utiliza el tema claro/oscuro del sistema.

## Seguridad y pruebas

Ingress acepta únicamente conexiones del proxy de Home Assistant y las mutaciones requieren un token CSRF. Configuración, historial y secretos no se publican en GitHub. La exportación de partidos se guarda en la carpeta de configuración de la app; no contiene credenciales.

No se habilitan escrituras ni programación por defecto. Se requiere validación real en la Raspberry Pi del catálogo, tema, lectura de Calendar y Telegram antes de poner en producción. La versión anterior utilizaba nombres de equipo globales: selecciona nuevamente los equipos desde el catálogo oficial para evitar migraciones ambiguas.

La carga del catálogo espera las opciones válidas del selector antes de leer la selección. Si el portal no selecciona ninguna, elige explícitamente la temporada publicada más reciente.


Al marcar un equipo, el prefijo se propone según su competición (por ejemplo, 🏒 Jun: o 🏒 2 Aut.:). Es editable y los prefijos guardados no se sobrescriben. El panel lista los equipos seguidos con liga y prefijo.

