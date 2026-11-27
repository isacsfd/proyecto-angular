"""Chat en tiempo real (WebSocket): autenticación, presencia y sincronización.

Cubre el requisito del parcial 2: comunicación entre dos clientes conectados
simultáneamente, presencia actualizada al conectar/desconectar y persistencia
de la conexión (ping/pong).
"""

import pytest
from starlette.websockets import WebSocketDisconnect

from .conftest import crear_usuario, token_de

URL = "/api/chat/ws?token={token}"


def _abrir(client, token):
    return client.websocket_connect(URL.format(token=token))


def test_ws_rechaza_conexion_sin_token(client):
    with pytest.raises(WebSocketDisconnect) as info:
        with client.websocket_connect("/api/chat/ws"):
            pass
    assert info.value.code == 4401


def test_ws_rechaza_token_invalido(client):
    with pytest.raises(WebSocketDisconnect) as info:
        with client.websocket_connect("/api/chat/ws?token=token-falso-123"):
            pass
    assert info.value.code == 4401


def test_ws_dos_clientes_sincronizan_mensajes(client, db):
    """Evidencia del parcial: dos clientes conectados reciben el mismo mensaje
    en tiempo real y la presencia refleja conexión/desconexión."""
    admin = crear_usuario(db, rol="Administrador", identificacion="3001", nombre="Admin Chat")
    estudiante = crear_usuario(db, rol="Estudiante", identificacion="3002", nombre="Estudiante Chat")
    token_admin = token_de(client, admin)
    token_est = token_de(client, estudiante)

    with _abrir(client, token_admin) as a:
        # Presencia inicial: solo el admin.
        presencia_a = a.receive_json()
        assert presencia_a["type"] == "presence"
        assert len(presencia_a["users"]) == 1

        with _abrir(client, token_est) as b:
            presencia_b = b.receive_json()
            assert presencia_b["type"] == "presence"
            assert {u["name"] for u in presencia_b["users"]} == {"Admin Chat", "Estudiante Chat"}

            # El admin también recibe la presencia actualizada.
            presencia_a2 = a.receive_json()
            assert len(presencia_a2["users"]) == 2

            # Mensaje del admin → llega a AMBOS clientes.
            a.send_json({"message": "hola desde el administrador"})
            eco_a = a.receive_json()
            assert eco_a["type"] == "message"
            assert eco_a["message"] == "hola desde el administrador"
            assert eco_a["name"] == "Admin Chat"
            eco_b = b.receive_json()
            assert eco_b["type"] == "message"
            assert eco_b["message"] == "hola desde el administrador"

        # El estudiante se desconecta → la presencia del admin se actualiza.
        presencia_a3 = a.receive_json()
        assert presencia_a3["type"] == "presence"
        assert len(presencia_a3["users"]) == 1


def test_ws_mismo_usuario_varias_pestanas(client, db):
    """Varias conexiones del mismo usuario: presencia sin duplicar y la
    primera pestaña sigue viva cuando se cierra la segunda."""
    usuario = crear_usuario(db, rol="Estudiante", identificacion="3003", nombre="Dos Pestanas")
    token = token_de(client, usuario)

    with _abrir(client, token) as a:
        assert len(a.receive_json()["users"]) == 1
        with _abrir(client, token) as b:
            assert len(b.receive_json()["users"]) == 1  # deduplicado por usuario
            assert len(a.receive_json()["users"]) == 1

            b.send_json({"message": "mensaje desde la segunda pestana"})
            assert a.receive_json()["message"] == "mensaje desde la segunda pestana"
            assert b.receive_json()["message"] == "mensaje desde la segunda pestana"

        # Al cerrar la segunda pestaña el usuario sigue conectado por la
        # primera: no hay broadcast de presencia y el canal sigue operativo.
        a.send_json({"message": "la primera pestana sigue viva"})
        assert a.receive_json()["message"] == "la primera pestana sigue viva"


def test_ws_ping_pong_mantiene_conexion(client, db):
    usuario = crear_usuario(db, rol="Estudiante", identificacion="3004", nombre="Usuario Ping")
    token = token_de(client, usuario)
    with _abrir(client, token) as ws:
        ws.receive_json()  # presencia inicial
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}


def test_ws_mensaje_vacio_no_se_difunde(client, db):
    usuario = crear_usuario(db, rol="Estudiante", identificacion="3005", nombre="Usuario Vacio")
    token = token_de(client, usuario)
    with _abrir(client, token) as ws:
        ws.receive_json()  # presencia inicial
        ws.send_json({"message": "   "})
        # Lo siguiente que llega es el pong: el mensaje vacío no se difundió.
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}


def test_ws_recorta_mensajes_muy_largos(client, db):
    usuario = crear_usuario(db, rol="Estudiante", identificacion="3006", nombre="Usuario Largo")
    token = token_de(client, usuario)
    with _abrir(client, token) as ws:
        ws.receive_json()
        ws.send_json({"message": "x" * 5000})
        eco = ws.receive_json()
        assert eco["type"] == "message"
        assert len(eco["message"]) == 1000


# ─── Mensajes privados (1 a 1) ────────────────────────────────────────────────

def _hasta(ws, tipo):
    """Consume tramas hasta encontrar el tipo pedido (presencia/historial no estorban)."""
    while True:
        dato = ws.receive_json()
        if dato["type"] == tipo:
            return dato


def test_privado_entrega_al_destinatario_y_eco_al_emisor(client, db):
    """A envía privado a B: lo reciben AMBOS (eco marcado propio) y nadie más."""
    emisor = crear_usuario(db, rol="Estudiante", identificacion="3007", nombre="Emisor Privado")
    receptor = crear_usuario(db, rol="Administrador", identificacion="3008", nombre="Receptor Privado")
    token_emisor = token_de(client, emisor)
    token_receptor = token_de(client, receptor)

    with _abrir(client, token_emisor) as ws_a, _abrir(client, token_receptor) as ws_b:
        ws_a.receive_json()  # presencia inicial A
        ws_b.receive_json()  # presencia inicial B

        ws_a.send_json({"type": "private", "destinatario": receptor.id, "message": "secreto para ti"})

        eco = _hasta(ws_a, "private")
        assert eco["message"] == "secreto para ti"
        assert eco["propio"] is True
        assert eco["destinatario_id"] == receptor.id
        assert eco["user_id"] == emisor.id

        recibido = _hasta(ws_b, "private")
        assert recibido["message"] == "secreto para ti"
        assert recibido["propio"] is False
        assert recibido["user_id"] == emisor.id
        assert recibido["name"] == "Emisor Privado"


def test_privado_no_llega_a_tercero(client, db):
    """Un tercer usuario conectado NO recibe el mensaje privado de otros."""
    emisor = crear_usuario(db, rol="Estudiante", identificacion="3009", nombre="A Privado")
    receptor = crear_usuario(db, rol="Administrador", identificacion="3010", nombre="B Privado")
    tercero = crear_usuario(db, rol="Docente", identificacion="3011", nombre="C Ajeno")
    token_a = token_de(client, emisor)
    token_b = token_de(client, receptor)
    token_c = token_de(client, tercero)

    with _abrir(client, token_a) as ws_a, _abrir(client, token_b) as ws_b, _abrir(client, token_c) as ws_c:
        ws_a.receive_json()
        ws_b.receive_json()
        ws_c.receive_json()

        ws_a.send_json({"type": "private", "destinatario": receptor.id, "message": "privado A-B"})
        _hasta(ws_a, "private")
        _hasta(ws_b, "private")

        # C sigue conectado: lo único que recibe después del privado es el pong
        # (si el servidor difundiera el privado al grupo, este assertion falla).
        ws_c.send_json({"type": "ping"})
        assert _hasta(ws_c, "pong") == {"type": "pong"}


def test_privado_no_puede_suplantar_al_emisor(client, db):
    """El servidor fija el remitente desde el JWT: el campo user_id del cliente
    se ignora por completo."""
    emisor = crear_usuario(db, rol="Estudiante", identificacion="3012", nombre="Emisor Real")
    receptor = crear_usuario(db, rol="Administrador", identificacion="3013", nombre="Receptor Real")
    token_emisor = token_de(client, emisor)
    token_receptor = token_de(client, receptor)

    with _abrir(client, token_emisor) as ws_a, _abrir(client, token_receptor) as ws_b:
        ws_a.receive_json()
        ws_b.receive_json()

        # Intento de suplantación: declara un user_id que no es el suyo.
        ws_a.send_json(
            {
                "type": "private",
                "destinatario": receptor.id,
                "message": "aparento ser otro",
                "user_id": 999999,
                "name": "Falso Nombre",
            }
        )

        # El servidor entrega el eco al emisor con SU identidad real del JWT…
        eco = _hasta(ws_a, "private")
        assert eco["user_id"] == emisor.id
        assert eco["name"] == "Emisor Real"
        assert eco["propio"] is True

        # …y al receptor con la identidad REAL (el user_id falso del cliente se ignora).
        recibido = _hasta(ws_b, "private")
        assert recibido["message"] == "aparento ser otro"
        assert recibido["user_id"] == emisor.id
        assert recibido["name"] == "Emisor Real"
        assert recibido["propio"] is False


def test_privado_historial_solo_para_participantes(client, db):
    """El historial REST solo muestra el par solicitado al participante; un
    tercero no puede consultar mensajes ajenos y al reconectar el destinatario
    recibe su historial privado."""
    emisor = crear_usuario(db, rol="Estudiante", identificacion="3014", nombre="Hist Emisor")
    receptor = crear_usuario(db, rol="Administrador", identificacion="3015", nombre="Hist Receptor")
    tercero = crear_usuario(db, rol="Docente", identificacion="3016", nombre="Hist Ajeno")
    token_a = token_de(client, emisor)
    token_c = token_de(client, tercero)

    with _abrir(client, token_a) as ws_a, _abrir(client, token_de(client, receptor)) as ws_b:
        ws_a.receive_json()
        ws_b.receive_json()
        ws_a.send_json({"type": "private", "destinatario": receptor.id, "message": "historial mío"})
        _hasta(ws_a, "private")
        _hasta(ws_b, "private")

    # (tras cerrar ambos) El emisor consulta su par con el receptor: 1 mensaje propio.
    respuesta = client.get(f"/api/chat/privados/{receptor.id}", headers={"Authorization": f"Bearer {token_a}"})
    assert respuesta.status_code == 200, respuesta.text
    filas = respuesta.json()
    assert len(filas) == 1
    assert filas[0]["mensaje"] == "historial mío"
    assert filas[0]["propio"] is True
    assert filas[0]["destinatario_id"] == receptor.id

    # Un tercero conectado no puede ver los mensajes de A-B: su par queda vacío.
    ajeno = client.get(f"/api/chat/privados/{receptor.id}", headers={"Authorization": f"Bearer {token_c}"})
    assert ajeno.status_code == 200
    assert ajeno.json() == []

    # Y sin autenticación: denegado.
    assert client.get(f"/api/chat/privados/{receptor.id}").status_code == 401

    # Al reconectar, el destinatario recibe su historial privado por el WS.
    with _abrir(client, token_de(client, receptor)) as ws_b:
        historial = _hasta(ws_b, "historial_privado")
        assert len(historial["mensajes"]) == 1
        assert historial["mensajes"][0]["mensaje"] == "historial mío"
        assert historial["mensajes"][0]["propio"] is False


def test_privado_a_desconectado_queda_guardado(client, db):
    """Si el destinatario no está conectado, el emisor recibe un aviso de
    entrega pendiente y el mensaje queda consultable en el historial."""
    emisor = crear_usuario(db, rol="Estudiante", identificacion="3017", nombre="Emisor Fuera")
    receptor = crear_usuario(db, rol="Administrador", identificacion="3018", nombre="Receptor Fuera")
    token = token_de(client, emisor)

    with _abrir(client, token) as ws_a:
        ws_a.receive_json()
        ws_a.send_json({"type": "private", "destinatario": receptor.id, "message": "para cuando vuelvas"})
        aviso = _hasta(ws_a, "aviso")
        assert aviso["estado"] == "pendiente"
        assert aviso["destinatario_id"] == receptor.id

    respuesta = client.get(
        f"/api/chat/privados/{receptor.id}",
        headers={"Authorization": f"Bearer {token_de(client, emisor)}"},
    )
    assert respuesta.status_code == 200
    assert [f["mensaje"] for f in respuesta.json()] == ["para cuando vuelvas"]


def test_privado_destinatario_invalido_o_uno_mismo(client, db):
    """Errores de destinatario devuelven avisos al emisor sin cerrar el WS."""
    usuario = crear_usuario(db, rol="Estudiante", identificacion="3019", nombre="Emisor Errores")
    token = token_de(client, usuario)

    with _abrir(client, token) as ws:
        ws.receive_json()
        # A sí mismo.
        ws.send_json({"type": "private", "destinatario": usuario.id, "message": "eco a mí"})
        assert _hasta(ws, "aviso")["estado"] == "error"
        # Inexistente.
        ws.send_json({"type": "private", "destinatario": 999999, "message": "al vacío"})
        assert _hasta(ws, "aviso")["estado"] == "error"
        # Sin id numérico.
        ws.send_json({"type": "private", "destinatario": "abc", "message": "raro"})
        assert _hasta(ws, "aviso")["estado"] == "error"
        # La conexión sigue viva.
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}
