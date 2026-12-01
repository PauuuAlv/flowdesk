import { Component, inject, output, signal } from '@angular/core';

import { Client } from '../../../core/models/client.models';
import { ClientService } from '../../../core/services/client.service';

/**
 * Alta rápida de cliente desde cualquier formulario donde se elige uno
 * (ticket, contrato, oportunidad, cotización, actividad…), para no salir del
 * flujo cuando el cliente todavía no existe.
 */
@Component({
  selector: 'app-quick-client-dialog',
  template: `
    <div class="modal-backdrop quick" role="presentation" (click)="closed.emit()">
      <section class="dialog" role="dialog" aria-modal="true" aria-labelledby="quick-client-title" (click)="$event.stopPropagation()">
        <h2 id="quick-client-title">Nuevo cliente</h2>
        <p>Se registra con lo básico; después puedes completar sus datos y contactos.</p>
        <div class="dialog-grid">
          <label class="full">Empresa *<input [value]="company()" (input)="company.set(value($event))" maxlength="120" /></label>
          <label>Contacto principal *<input [value]="contact()" (input)="contact.set(value($event))" maxlength="120" /></label>
          <label>Correo *<input type="email" [value]="email()" (input)="email.set(value($event))" maxlength="255" /></label>
          <label>Teléfono<input type="tel" [value]="phone()" (input)="phone.set(value($event))" maxlength="30" /></label>
          <label>RFC<input [value]="taxId()" (input)="taxId.set(value($event))" maxlength="20" /></label>
        </div>
        @if (error()) {
          <p class="error" role="alert">{{ error() }}</p>
        }
        <div class="dialog-actions">
          <button type="button" class="secondary" (click)="closed.emit()">Cancelar</button>
          <button type="button" class="primary" [disabled]="busy()" (click)="save()">{{ busy() ? 'Guardando…' : 'Crear cliente' }}</button>
        </div>
      </section>
    </div>
  `,
  styleUrl: '../../../features/products/register-concept-dialog.scss',
  styles: `.quick { z-index: 1100; }`,
})
export class QuickClientDialog {
  private readonly service = inject(ClientService);
  readonly created = output<Client>();
  readonly closed = output<void>();

  readonly company = signal('');
  readonly contact = signal('');
  readonly email = signal('');
  readonly phone = signal('');
  readonly taxId = signal('');
  readonly busy = signal(false);
  readonly error = signal('');

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  save(): void {
    const email = this.email().trim().toLowerCase();
    if (this.company().trim().length < 2) return this.error.set('Escribe el nombre de la empresa.');
    if (this.contact().trim().length < 2) return this.error.set('Escribe el nombre del contacto.');
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) return this.error.set('Escribe un correo válido.');
    if (this.phone() && !/^[0-9+()\-\s.]*$/.test(this.phone())) return this.error.set('El teléfono solo admite números y símbolos telefónicos.');
    this.busy.set(true);
    this.error.set('');
    this.service
      .save({
        company_name: this.company().trim(),
        contact_name: this.contact().trim(),
        email,
        phone: this.phone().trim() || null,
        tax_id: this.taxId().replace(/\s+/g, '').toUpperCase() || null,
        notes: null,
      })
      .subscribe({
        next: (client) => {
          this.busy.set(false);
          this.created.emit(client);
        },
        error: (e: Error) => {
          this.busy.set(false);
          this.error.set(
            e.message === 'DUPLICATE_EMAIL'
              ? 'Ya existe un cliente con ese correo: búscalo en la lista.'
              : 'No fue posible crear el cliente.',
          );
        },
      });
  }
}
