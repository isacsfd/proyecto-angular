"""Chat en tiempo real para usuarios autenticados (parcial 2 + mejoras).

Contrato del WebSocket /api/chat/ws:
  - Conexión:  wss://host/api/chat/ws?token=<JWT>  (los navegadores no pueden
    enviar headers Authorization en WebSocket, por eso el token viaja en la
    consulta; se valida igual que un Bearer: firma, vigencia y usuario activo).
  - Entrante:  {"type": "ping"}                      â†’ {"type": "pong"}
               {"message": "texto"}                  → difusión grupal
               {"type": "private", "destinatario": <id>, "message": "texto"}
                                                        â†’ mensaje privado
  - Saliente:  {"type": "presence", "users": [{id, name}, ...]}
               {"type": "message", "user_id", "name", "message", "sent_at"}
               {"type": "private", "user_id" (emisor), "name", "message",
                                    "sent_at", "destinatario_id", "propio"}
               {"type": "historial_privado", "mensajes": [...]}
               {"type": "aviso", "estado", "detalle"}
               {"type": "pong"}

Seguridad del mensaje privado:
  * La identidad del emisor SIEMPRE sale del JWT de la conexión: el cliente
    no declara ni puede suplantar el remitente.
  * El mensaje privado solo se entrega al destinatario (todas sus pestañas) y
    en eco al propio emisor; nunca se difunde al grupo ni a terceros.
  * Persistencia en la tabla chat_mensajes: emisor y destinatario pueden
    consultar su historial (al conectar y vía GET /api/chat/privados/{id});
    un tercero no puede obtenerlo.
  * Si el destinatario no está conectado, el mensaje queda guardado y el
    emisor recibe un aviso de entrega pendiente.

Un mismo usuario puede abrir varias pestañas: todas sus conexiones reciben
los mensajes y la presencia se deduplica por usuario (no hay conexiones
huérfanas).
"""
import json
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy import or_

from auth import _decodificar_token, verificar_token
from database import SessionLocal, get_db
from models.models import ChatMensaje, UserTable

router = APIRouter(prefix="/api/chat", tags=["Chat en tiempo real"])

LARGO_MAX_MENSAJE = 1000
CODIGO_NO_AUTENTICADO = 4401
CODIGO_MENSAJE_INVALIDO = 4403
HISTORIAL_PRIVADO_MAX = 50
HISTORIAL_REST_MAX = 200


class ChatHub:
    """Registro de conexiones activas por usuario (soporta varias pestañas)."""

    def __init__(self) -> None:
        self.conexiones: dict[int, list[WebSocket]] = {}
        self.nombres: dict[int, str] = {}

    def conectar(self, websocket: WebSocket, user_id: int, nombre: str) -> None:
        self.conexiones.setdefault(user_id, []).append(websocket)
        self.nombres[user_id] = nombre

    def desconectar(self, websocket: WebSocket, user_id: int) -> bool:
        """Quita una conexión. Devuelve True si el usuario quedó sin conexiones."""
        sockets = self.conexiones.get(user_id)
        if sockets is None:
            return True
        restantes = [s for s in sockets if s is not websocket]
        if restantes:
            self.conexiones[user_id] = restantes
            return False
        self.conexiones.pop(user_id, None)
        self.nombres.pop(user_id, None)
        return True

    def usuarios(self) -> list[dict[str, Any]]:
        return [{"id": uid, "name": self.nombres[uid]} for uid in self.conexiones]

    async def difundir(self, payload: dict[str, Any]) -> None:
        caidas: list[tuple[int, WebSocket]] = []
        for uid, sockets in self.conexiones.items():
            for socket in sockets:
                try:
                    await socket.send_text(json.dumps(payload, ensure_ascii=False))
                except Exception:
                    caidas.append((uid, socket))
        for uid, socket in caidas:
            self.desconectar(socket, uid)

    async def enviar_a_usuario(self, user_id: int, payload: dict[str, Any]) -> bool:
        """Envía a todas las pestañas de un usuario. False si no está conectado."""
        sockets = list(self.conexiones.get(user_id, []))
        caidas: list[tuple[int, WebSocket]] = []
        for socket in sockets:
            try:
                await socket.send_text(json.dumps(payload, ensure_ascii=False))
            except Exception:
                caidas.append((user_id, socket))
        for uid, socket in caidas:
            self.desconectar(socket, uid)
        return bool(sockets)

    async def entrar(self, websocket: WebSocket, user_id: int, nombre: str) -> None:
        await websocket.accept()
        self.conectar(websocket, user_id, nombre)
        await self.difundir({"type": "presence", "users": self.usuarios()})

    async def salir(self, websocket: WebSocket, user_id: int) -> None:
        quedo_sin_conexiones = self.desconectar(websocket, user_id)
        if quedo_sin_conexiones:
            # Solo cambia la presencia si el usuario se fue del todo.
            await self.difundir({"type": "presence", "users": self.usuarios()})


hub = ChatHub()


def _identidad_por_token(db, token: str) -> tuple[int, str] | None:
    """Valida el JWT y devuelve (user_id, nombre) o None con el motivo en None.

    Levanta HTTPException(401) con el motivo concreto: el llamador la traduce
    a un cierre limpio del WebSocket (código 4401).
    """
    if not token:
        raise HTTPException(status_code=401, detail="Autenticación requerida")
    try:
        claims = _decodificar_token(token)
    except HTTPException as exc:
        # _decodificar_token reporta token inválido/expirado como HTTPException.
        raise HTTPException(status_code=401, detail=str(exc.detail)) from exc
    user_id = claims.get("id")
    if not isinstance(user_id, int) or user_id <= 0:
        raise HTTPException(status_code=401, detail="Token inválido")
    user = db.query(UserTable).filter(UserTable.id == user_id).first()
    if not user or not user.rol:
        raise HTTPException(status_code=401, detail="Usuario no autorizado")
    return user.id, user.nombre


def _guardar_mensaje(db, remitente_id: int, destinatario_id: int | None, mensaje: str) -> ChatMensaje:
    fila = ChatMensaje(
        remitente_id=remitente_id,
        destinatario_id=destinatario_id,
        mensaje=mensaje,
    )
    db.add(fila)
    db.commit()
    db.refresh(fila)
    return fila


def _marca_tiempo() -> str:
    return datetime.now(timezone.utc).isoformat()


def _historial_privado(db, user_id: int) -> list[dict[str, Any]]:
    """Últimos mensajes privados que involucren SOLO a user_id (fallo cerrado).

    El cliente recibe {remitente_id, remitente_nombre, destinatario_id,
    mensaje, sent_at, propio} para agrupar por interlocutor.
    """
    filas = (
        db.query(ChatMensaje)
        .filter(ChatMensaje.destinatario_id.isnot(None))
        .filter(
            or_(
                ChatMensaje.remitente_id == user_id,
                ChatMensaje.destinatario_id == user_id,
            )
        )
        .order_by(ChatMensaje.creado_en.desc(), ChatMensaje.id.desc())
        .limit(HISTORIAL_PRIVADO_MAX)
        .all()
    )
    filas.reverse()

    nombres: dict[int, str] = {}
    salida: list[dict[str, Any]] = []
    for fila in filas:
        for id_usuario in (fila.remitente_id, fila.destinatario_id):
            if id_usuario is not None and id_usuario not in nombres:
                usuario = db.query(UserTable).filter(UserTable.id == id_usuario).first()
                nombres[id_usuario] = usuario.nombre if usuario else f"#{id_usuario}"
        salida.append(
            {
                "remitente_id": fila.remitente_id,
                "remitente_nombre": nombres.get(fila.remitente_id, f"#{fila.remitente_id}"),
                "destinatario_id": fila.destinatario_id,
                "mensaje": fila.mensaje,
                "sent_at": fila.creado_en.isoformat() if fila.creado_en else None,
                "propio": fila.remitente_id == user_id,
            }
        )
    return salida


@router.get("/privados/{otro_id}")
def historial_privado(
    otro_id: int,
    db=Depends(get_db),
    token_data: dict = Depends(verificar_token),
):
    """Historial privado entre el usuario autenticado y otro usuario.

    Solo el emisor y el destinatario pueden consultarlo: el JWT determina
    la identidad y la consulta se limita a ese par. Fallo cerrado 404 si el
    otro usuario no existe.
    """
    otro = db.query(UserTable).filter(UserTable.id == otro_id).first()
    if not otro:
        raise HTTPException(status_code=404, detail="El usuario indicado no existe.")
    mio = int(token_data["id"])
    filas = (
        db.query(ChatMensaje)
        .filter(
            ChatMensaje.destinatario_id.isnot(None),
            or_(
                (ChatMensaje.remitente_id == mio) & (ChatMensaje.destinatario_id == otro_id),
                (ChatMensaje.remitente_id == otro_id) & (ChatMensaje.destinatario_id == mio),
            ),
        )
        .order_by(ChatMensaje.creado_en.asc(), ChatMensaje.id.asc())
        .limit(HISTORIAL_REST_MAX)
        .all()
    )
    nombres = {mio: token_data.get("nombre") or "Tú", otro_id: otro.nombre}
    return [
        {
            "remitente_id": fila.remitente_id,
            "remitente_nombre": nombres.get(fila.remitente_id, f"#{fila.remitente_id}"),
            "destinatario_id": fila.destinatario_id,
            "mensaje": fila.mensaje,
            "sent_at": fila.creado_en.isoformat() if fila.creado_en else None,
            "propio": fila.remitente_id == mio,
        }
        for fila in filas
    ]


@router.websocket("/ws")
async def realtime_chat(websocket: WebSocket, token: str = ""):
    db = SessionLocal()
    user_id: int | None = None
    try:
        try:
            identidad = _identidad_por_token(db, token)
        except HTTPException as exc:
            await websocket.close(
                code=CODIGO_NO_AUTENTICADO, reason=str(exc.detail)[:120]
            )
            return
        assert identidad is not None
        user_id, nombre = identidad

        await hub.entrar(websocket, user_id, nombre)
        # Historial privado propio al conectar (solo si tiene mensajes: los
        # clientes antiguos y el chat grupal no dependen de esta trama).
        historial = _historial_privado(db, user_id)
        if historial:
            await websocket.send_text(
                json.dumps(
                    {"type": "historial_privado", "mensajes": historial},
                    ensure_ascii=False,
                )
            )
        while True:
            try:
                payload = await websocket.receive_json()
            except ValueError:
                # JSON malformado: se cierra con código de protocolo, sin romper
                # el bucle de los demás usuarios.
                await websocket.close(
                    code=CODIGO_MENSAJE_INVALIDO, reason="Mensaje inválido"
                )
                return
            if not isinstance(payload, dict):
                await websocket.close(
                    code=CODIGO_MENSAJE_INVALIDO, reason="Mensaje inválido"
                )
                return
            tipo = str(payload.get("type", ""))

            if tipo == "ping":
                await websocket.send_text(json.dumps({"type": "pong"}))
                continue

            mensaje = str(payload.get("message", "")).strip()[:LARGO_MAX_MENSAJE]
            if not mensaje:
                continue

            if tipo == "private":
                destino_id = payload.get("destinatario")
                # Validación en el servidor: el emisor SIEMPRE es el usuario
                # del JWT (el cliente no declara la identidad).
                if not isinstance(destino_id, int) or destino_id <= 0:
                    await hub.enviar_a_usuario(
                        user_id,
                        {"type": "aviso", "estado": "error", "detalle": "Destinatario no válido."},
                    )
                    continue
                if destino_id == user_id:
                    await hub.enviar_a_usuario(
                        user_id,
                        {
                            "type": "aviso",
                            "estado": "error",
                            "detalle": "No puedes enviarte un mensaje privado a ti mismo.",
                        },
                    )
                    continue
                destino = db.query(UserTable).filter(UserTable.id == destino_id).first()
                if not destino or not destino.rol:
                    await hub.enviar_a_usuario(
                        user_id,
                        {
                            "type": "aviso",
                            "estado": "error",
                            "detalle": "El destinatario indicado no existe.",
                        },
                    )
                    continue

                _guardar_mensaje(db, user_id, destino_id, mensaje)
                stamp = _marca_tiempo()
                # Eco al emisor (marcado como propio)â€¦
                await hub.enviar_a_usuario(
                    user_id,
                    {
                        "type": "private",
                        "user_id": user_id,
                        "name": nombre,
                        "message": mensaje,
                        "sent_at": stamp,
                        "destinatario_id": destino_id,
                        "propio": True,
                    },
                )
                # â€¦y entrega SOLO al destinatario: nunca al grupo ni a terceros.
                entregado = await hub.enviar_a_usuario(
                    destino_id,
                    {
                        "type": "private",
                        "user_id": user_id,
                        "name": nombre,
                        "message": mensaje,
                        "sent_at": stamp,
                        "destinatario_id": destino_id,
                        "propio": False,
                    },
                )
                if not entregado:
                    await hub.enviar_a_usuario(
                        user_id,
                        {
                            "type": "aviso",
                            "estado": "pendiente",
                            "detalle": (
                                "El destinatario no está conectado: lo recibirá "
                                "en cuanto vuelva a entrar."
                            ),
                            "destinatario_id": destino_id,
                        },
                    )
                continue

            # Mensaje grupal (comportamiento original, sin persistencia).
            await hub.difundir(
                {
                    "type": "message",
                    "user_id": user_id,
                    "name": nombre,
                    "message": mensaje,
                    "sent_at": _marca_tiempo(),
                }
            )
    except WebSocketDisconnect:
        pass
    finally:
        if user_id is not None:
            await hub.salir(websocket, user_id)
        db.close()
