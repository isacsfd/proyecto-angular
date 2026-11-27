/**
 * chat-privado.ts — Lógica PURA de conversaciones privadas del chat.
 *
 * Extraída del componente para que el enrutamiento de mensajes privados sea
 * testeable sin WebSocket: dado el estado de conversaciones y un evento del
 * socket, devuelve el nuevo estado (inmutabilidad, sin efectos secundarios).
 */
import {
  ChatAvisoWS,
  ChatEventoWS,
  ChatHistorialWS,
  ChatPrivadoWS,
} from '../../../../core/models';

/** Conversaciones privadas agrupadas por id del interlocutor. */
export type ConversacionesPrivadas = Record<number, ChatPrivadoWS[]>;

/** Mensaje privado normalizado para pintar en la conversación. */
export interface MensajePrivado {
  user_id: number;
  name: string;
  message: string;
  sent_at: string | null;
  propio: boolean;
}

/** Interlocutores con conversación activa (ids). */
export function interlocutoresDe(conversaciones: ConversacionesPrivadas): number[] {
  return Object.keys(conversaciones)
    .map((k) => Number(k))
    .filter((id) => Number.isFinite(id) && (conversaciones[id] ?? []).length > 0)
    .sort((a, b) => a - b);
}

/** Conversación con un interlocutor (siempre lista, aunque esté vacía). */
export function mensajesDe(
  conversaciones: ConversacionesPrivadas,
  interlocutor: number,
): MensajePrivado[] {
  return (conversaciones[interlocutor] ?? []).map((m) => ({
    user_id: m.user_id,
    name: m.name,
    message: m.message,
    sent_at: m.sent_at,
    propio: m.propio,
  }));
}

/**
 * Aplica un evento del socket al estado de conversaciones privadas.
 * - `private`: agrega el mensaje a la conversación del interlocutor
 *   (para el emisor es el destinatario; para el destinatario, el remitente).
 * - `historial_privado`: reconstruye las conversaciones desde el backend.
 * - Resto de eventos: devuelve el estado sin cambios.
 */
export function aplicarEventoPrivado(
  conversaciones: ConversacionesPrivadas,
  evento: ChatEventoWS,
): ConversacionesPrivadas {
  if (evento.type === 'historial_privado') {
    return reconstruirDesdeHistorial(conversaciones, evento as ChatHistorialWS);
  }
  if (evento.type !== 'private') {
    return conversaciones;
  }
  const mensaje = evento as ChatPrivadoWS;
  // El interlocutor es "el otro": destinatario si soy el emisor, remitente si no.
  const interlocutor = mensaje.propio ? mensaje.destinatario_id : mensaje.user_id;
  if (!Number.isFinite(interlocutor) || interlocutor <= 0) {
    return conversaciones;
  }
  return {
    ...conversaciones,
    [interlocutor]: [...(conversaciones[interlocutor] ?? []), mensaje],
  };
}

function reconstruirDesdeHistorial(
  conversaciones: ConversacionesPrivadas,
  evento: ChatHistorialWS,
): ConversacionesPrivadas {
  let estado = conversaciones;
  for (const fila of evento.mensajes ?? []) {
    estado = aplicarEventoPrivado(estado, {
      type: 'private',
      user_id: fila.remitente_id,
      name: fila.remitente_nombre,
      message: fila.mensaje,
      sent_at: fila.sent_at ?? '',
      destinatario_id: fila.destinatario_id,
      propio: fila.propio,
    });
  }
  return estado;
}

/** Payload saliente para el mensaje privado (el emisor NO viaja: lo pone el JWT). */
export function payloadPrivado(destinatario: number, mensaje: string): string {
  return JSON.stringify({ type: 'private', destinatario, message: mensaje });
}

/** Aviso del backend convertido en texto legible (entrega pendiente o error). */
export function textoDeAviso(aviso: ChatAvisoWS): string {
  return aviso.detalle?.trim() || 'No se pudo entregar el mensaje privado.';
}
