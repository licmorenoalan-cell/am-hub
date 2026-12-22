# Contención propuesta para el registro fiscal

La migración de auditoría ya está instalada y quedó vacía. No cargar evidencias ni encender el publicador antes de ejecutar y verificar `deploy/fiscal_worker_events_lockdown.sql`. El cambio solo activa RLS sin políticas y revoca privilegios de tabla y columnas para roles alcanzables desde Data API. No modifica esquemas expuestos globalmente, otras tablas, tarjetas, roles ni banderas. No aplicar en producción sin autorización.

Después de aplicar, repetir consulta a `pg_class`, `pg_policy` y `has_(any_column|table)_privilege`, incluyendo membresías de `authenticator` y `BYPASSRLS`. Exigir RLS activo, cero políticas, sin acceso de roles API. El propietario de mantenimiento conserva su acceso actual. No revertir exponiendo privilegios a la API; si hace falta acceso operativo, aprovisionar roles privados dedicados con políticas y permisos explícitos en un próximo cambio.

## Preflight desactivado

El checkout de ensayo puede ejecutar `python -m am_hub_fiscal_scheduler --scope /ruta/privada/alcance.json` sin DSN ni archivo: debe responder `disabled`. No instalar servicio o timer. En un runner aislado futuro, usar un rol PostgreSQL dedicado de solo lectura, sin heredar privilegios de escritura, restringido por cuenta/ficha/tarjeta. Verificar que la protección no dependa solo de que el cliente SQL elija una transacción READ ONLY. Preferir una vista o función de consulta con mínimo alcance (a validar por separado), no una credencial de propietario ni SELECT irrestricto de contribuyentes. Este preflight valida inventario y calendario; no es un conector ARCA.

La consulta de portal requiere sesión nueva y admitida para el titular, período y obligación exactos, sin reutilizar cookies ni credenciales bloqueadas. El primer caso puede ser una DDJJ ya presentada, sin escrita externa; la descarga requiere autorización aparte. El publicador, las banderas y los trámites permanecen apagados. Ver [guía de aceptación](fiscal-worker-acceptance.md).
