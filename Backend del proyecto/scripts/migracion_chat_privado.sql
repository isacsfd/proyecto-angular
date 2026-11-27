-- migracion_chat_privado.sql — Tabla de mensajes del chat (grupal y privado)
-- =========================================================================
-- Migración PREPARADA Y REVISABLE para bases de datos existentes (Neon).
-- NO se ha ejecutado en producción: requiere autorización explícita.
--
-- Nota: la aplicación ya declara este modelo (models.models.ChatMensaje) y
-- `Base.metadata.create_all` crea la tabla nueva automáticamente al arrancar
-- (es no destructiva: nunca toca tablas existentes). Este script sirve para
-- crearla de forma controlada antes del despliegue o para entornos gestionados.
--
-- Idempotente: CREATE TABLE IF NOT EXISTS + índices IF NOT EXISTS.

CREATE TABLE IF NOT EXISTS chat_mensajes (
    id              SERIAL PRIMARY KEY,
    remitente_id    INTEGER      NOT NULL,
    destinatario_id INTEGER      NULL,
    mensaje         VARCHAR(1000) NOT NULL,
    creado_en       TIMESTAMP    NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_chat_mensajes_remitente_id
    ON chat_mensajes (remitente_id);
CREATE INDEX IF NOT EXISTS ix_chat_mensajes_destinatario_id
    ON chat_mensajes (destinatario_id);
CREATE INDEX IF NOT EXISTS ix_chat_mensajes_creado_en
    ON chat_mensajes (creado_en);

-- Sin cambios en tablas existentes ni en datos: la migración solo agrega la
-- tabla nueva. Para revertir (si fuera necesario, con autorización):
--   DROP TABLE IF EXISTS chat_mensajes;
