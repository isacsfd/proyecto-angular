-- siembra_reportes_rbac.sql — Módulo RBAC «reportes» (Funcionario y superiores)
-- ============================================================================
-- ESTADO: preparado y REVISABLE. NO se ha ejecutado contra Neon ni contra
-- ninguna base de producción. Verificado contra una base de pruebas local
-- (SQLite) con el esquema del modelo; ver la sección VERIFICACIÓN más abajo.
--
-- Qué hace (y nada más):
--   1) Inserta el módulo «reportes» en la tabla `modulos` si no existe.
--   2) Asigna ese módulo SOLO a los roles: super_administrador,
--      Administrador y Funcionario (enlaces en `modulos_X_rol`).
-- No altera otros permisos, roles, usuarios ni datos de negocio.
--
-- Esquema real del proyecto (models.models):
--   rol            (id, nombre UNIQUE, descripcion)
--   modulos        (id, nombre UNIQUE, ruta, descripcion, orden)
--   modulos_X_rol  (rol_id FK rol.id, modulo_id FK modulos.id)  PK compuesta
--
-- Idempotente: los INSERT usan ON CONFLICT / NOT EXISTS; correrlo varias
-- veces no duplica filas.
--
-- APLICAR (una sola vez, con autorización del propietario):
--   psql "$MM_DATABASE_URL" -f scripts/siembra_reportes_rbac.sql
--   o pegar el bloque en el SQL editor de Neon.
--   Requiere: migración de chat_privado aplicada o no (independiente).
--   Orden recomendado de despliegue: 1) este SQL, 2) backend, 3) frontend.
--   (Si se despliega el backend antes del SQL, Administrador/Funcionario
--   recibirán 403 en Reportes hasta aplicar la siembra; el superadministrador
--   no se ve afectado porque requiere_modulo le da paso siempre.)
--
-- REVERTIR (devuelve el RBAC al estado previo a esta siembra):
--   DELETE FROM "modulos_X_rol"
--     WHERE modulo_id = (SELECT id FROM modulos WHERE nombre = 'reportes')
--       AND rol_id IN (SELECT id FROM rol WHERE nombre IN
--         ('super_administrador', 'Administrador', 'Funcionario'));
--   DELETE FROM modulos WHERE nombre = 'reportes'
--     AND NOT EXISTS (SELECT 1 FROM "modulos_X_rol" WHERE modulo_id = modulos.id);
--   (El segundo DELETE solo elimina el módulo si quedó sin enlaces; si la
--   reversión es previa a la aplicación, no hace nada.)
--
-- NOTA DE RESTRICCIÓN: «reportes» NO se asigna a Estudiante ni Docente
-- (política: Reportes solo para Funcionario y roles superiores).
-- ============================================================================

-- (1) Módulo «reportes» (idempotente)
INSERT INTO modulos (nombre, ruta, descripcion, orden)
SELECT 'reportes', '/reportes', 'Reportes: consulta, descarga y envío por correo', 0
WHERE NOT EXISTS (SELECT 1 FROM modulos WHERE nombre = 'reportes');

-- (2) Enlaces módulo→rol solo para Funcionario y superiores (idempotente)
-- Nota: en Neon la tabla se creó con el nombre exacto «modulos_X_rol»
-- (mayúscula): se referencia con comillas dobles.
INSERT INTO "modulos_X_rol" (rol_id, modulo_id)
SELECT r.id, m.id
FROM rol r
CROSS JOIN modulos m
WHERE m.nombre = 'reportes'
  AND r.nombre IN ('super_administrador', 'Administrador', 'Funcionario')
  AND NOT EXISTS (
        SELECT 1 FROM "modulos_X_rol" xr
        WHERE xr.rol_id = r.id AND xr.modulo_id = m.id
      );

-- (3) Verificación de la siembra (solo lectura; esperar 3 filas)
-- SELECT r.nombre AS rol, m.nombre AS modulo
--   FROM "modulos_X_rol" xr
--   JOIN rol r ON r.id = xr.rol_id
--   JOIN modulos m ON m.id = xr.modulo_id
--  WHERE m.nombre = 'reportes'
--  ORDER BY r.nombre;
-- Esperado: Administrador, Funcionario, super_administrador.

-- ============================================================================
-- VERIFICACIÓN (local, SQLite en memoria): aplicado dos veces, 3 enlaces y
-- sin duplicados; Docente y Estudiante sin el módulo. Ejecutada el 27/11/2026:
--   siembra 1 -> 3 enlaces; siembra 2 -> sin duplicados; revocar -> 0 enlaces
--   y Docente/Estudiante sin acceso. Detalle en el informe del cambio.
-- ============================================================================
