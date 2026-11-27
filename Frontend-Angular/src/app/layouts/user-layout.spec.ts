import { TestBed } from '@angular/core/testing';
import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { provideRouter } from '@angular/router';
import { describe, it, expect, beforeEach, vi } from 'vitest';

import { UserLayout } from './user-layout';
import { AuthService, Usuario } from '../core/services/auth.service';

/** Textos de los enlaces de navegación del portal. */
function textosNav(fixture: { nativeElement: HTMLElement }): string[] {
  return Array.from(fixture.nativeElement.querySelectorAll('a'))
    .map((a) => (a.textContent ?? '').replace(/\s+/g, ' ').trim())
    .filter(Boolean);
}

describe('UserLayout — acceso a Reportes en el portal', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    TestBed.resetTestingModule();
    sessionStorage.clear();
  });
  afterEach(() => vi.useRealTimers());

  function montarConRol(rol: string) {
    TestBed.configureTestingModule({
      imports: [UserLayout],
      providers: [
        provideRouter([]),
        provideHttpClient(),
        provideHttpClientTesting(),
      ],
    });
    const auth = TestBed.inject(AuthService);
    const usuario: Usuario = { id: 1, nombre: 'T', rol, identificacion: '1', sede: 'Soledad' };
    auth.usuario.set(usuario);
    const fixture = TestBed.createComponent(UserLayout);
    fixture.detectChanges();
    return { fixture, auth };
  }

  it('Estudiante: el menú del portal NO muestra Reportes', () => {
    const { fixture } = montarConRol('Estudiante');
    expect(textosNav(fixture).some((t) => t.includes('Reportes'))).toBe(false);
  });

  it('Docente: el menú del portal NO muestra Reportes', () => {
    const { fixture } = montarConRol('Docente');
    expect(textosNav(fixture).some((t) => t.includes('Reportes'))).toBe(false);
  });

  it('Funcionario: el menú del portal SÍ muestra Reportes', () => {
    const { fixture } = montarConRol('Funcionario');
    expect(textosNav(fixture).some((t) => t.includes('Reportes'))).toBe(true);
  });
});