import { describe, it, expect } from 'vitest';

import {
  aplicarEventoPrivado,
  interlocutoresDe,
  mensajesDe,
  payloadPrivado,
  textoDeAviso,
} from './chat-privado';
import type { ConversacionesPrivadas } from './chat-privado';

const PRIVADO_RECIBIDO = {
  type: 'private' as const,
  user_id: 7,
  name: 'Emisor',
  message: 'hola privado',
  sent_at: '2026-11-27T12:00:00Z',
  destinatario_id: 42,
  propio: false,
};

describe('aplicarEventoPrivado', () => {
  it('agrega el mensaje privado a la conversación del remitente (yo receptor)', () => {
    const estado = aplicarEventoPrivado({}, PRIVADO_RECIBIDO);
    expect(Object.keys(estado).map(Number)).toEqual([7]);
    expect(estado[7][0].message).toBe('hola privado');
    expect(estado[7][0].propio).toBe(false);
  });

  it('el eco del emisor se agrupa bajo el DESTINATARIO (mi interlocutor)', () => {
    // Yo soy 42, el destinatario es 7: el eco (propio) agrupa con 7.
    const eco = { ...PRIVADO_RECIBIDO, user_id: 42, name: 'Tú (yo)', propio: true, destinatario_id: 7 };
    const estado = aplicarEventoPrivado({}, eco);
    expect(Object.keys(estado).map(Number)).toEqual([7]);
    expect(estado[7][0].propio).toBe(true);
  });

  it('acumula varios mensajes en orden y no muta el estado previo', () => {
    const inicial: ConversacionesPrivadas = aplicarEventoPrivado({}, PRIVADO_RECIBIDO);
    const segundo = aplicarEventoPrivado(inicial, PRIVADO_RECIBIDO);
    expect(inicial[7]).toHaveLength(1);
    expect(segundo[7]).toHaveLength(2);
  });

  it('los eventos de grupo, presencia y pong no alteran las conversaciones privadas', () => {
    const inicial = aplicarEventoPrivado({}, PRIVADO_RECIBIDO);
    for (const evento of [
      { type: 'message', user_id: 3, name: 'X', message: 'grupal', sent_at: 't' },
      { type: 'presence', users: [{ id: 3, name: 'X' }] },
      { type: 'pong' },
    ] as const) {
      const resultado = aplicarEventoPrivado(inicial, evento as never);
      expect(resultado).toBe(inicial);
    }
  });

  it('un privado con destinatario inválido no crea conversación', () => {
    const estado = aplicarEventoPrivado({}, { ...PRIVADO_RECIBIDO, propio: true, destinatario_id: 0 });
    expect(Object.keys(estado)).toEqual([]);
  });

  it('reconstruye las conversaciones desde el historial entregado al conectar', () => {
    const estado = aplicarEventoPrivado({}, {
      type: 'historial_privado',
      mensajes: [
        { remitente_id: 7, remitente_nombre: 'Ana', destinatario_id: 42, mensaje: 'm1', sent_at: 't1', propio: false },
        { remitente_id: 42, remitente_nombre: 'Yo', destinatario_id: 9, mensaje: 'm2', sent_at: 't2', propio: true },
      ],
    });
    expect(Object.keys(estado).map(Number).sort()).toEqual([7, 9]);
    expect(estado[7][0].message).toBe('m1');
    expect(estado[9][0].message).toBe('m2');
  });
});

describe('interlocutoresDe y mensajesDe', () => {
  it('lista interlocutores con mensajes, ordenados y sin conversaciones vacías', () => {
    const estado = aplicarEventoPrivado({}, PRIVADO_RECIBIDO);
    expect(interlocutoresDe(estado)).toEqual([7]);
    // Conversación vacía declarada: no cuenta como interlocutor.
    expect(interlocutoresDe({ ...estado, 8: [] })).toEqual([7]);
  });

  it('mensajesDe devuelve lista normalizada aunque no exista la conversación', () => {
    const estado = aplicarEventoPrivado({}, PRIVADO_RECIBIDO);
    const fila = mensajesDe(estado, 7)[0];
    expect(fila).toEqual({ user_id: 7, name: 'Emisor', message: 'hola privado', sent_at: '2026-11-27T12:00:00Z', propio: false });
    expect(mensajesDe(estado, 99)).toEqual([]);
  });
});

describe('payloadPrivado y textoDeAviso', () => {
  it('el payload privado NO incluye identidad del emisor (la fija el JWT del servidor)', () => {
    const trama = JSON.parse(payloadPrivado(7, 'mensaje'));
    expect(trama).toEqual({ type: 'private', destinatario: 7, message: 'mensaje' });
    expect('user_id' in trama).toBe(false);
    expect('name' in trama).toBe(false);
  });

  it('textoDeAviso expone el detalle de entrega pendiente o error', () => {
    expect(textoDeAviso({ type: 'aviso', estado: 'pendiente', detalle: 'El destinatario no está conectado.' }))
      .toBe('El destinatario no está conectado.');
    expect(textoDeAviso({ type: 'aviso', estado: 'error', detalle: '' })).toBe('No se pudo entregar el mensaje privado.');
  });
});