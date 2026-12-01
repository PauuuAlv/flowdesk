import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, output, signal } from '@angular/core';

import { PaymentTerms, Supplier } from '../../../core/models/supplier.models';
import { SupplierService } from '../../../core/services/supplier.service';

/** Alta rápida de proveedor desde la orden de compra (lo básico para pedirle). */
@Component({
  selector: 'app-quick-supplier-dialog',
  template: `
    <div class="modal-backdrop quick" role="presentation" (click)="closed.emit()">
      <section class="dialog" role="dialog" aria-modal="true" aria-labelledby="quick-supplier-title" (click)="$event.stopPropagation()">
        <h2 id="quick-supplier-title">Nuevo proveedor</h2>
        <p>Con esto basta para pedirle; sus precios y demás datos se completan en Proveedores.</p>
        <div class="dialog-grid">
          <label class="full">Empresa *<input [value]="company()" (input)="company.set(value($event))" maxlength="120" /></label>
          <label>Contacto<input [value]="contact()" (input)="contact.set(value($event))" maxlength="120" /></label>
          <label>Correo<input type="email" [value]="email()" (input)="email.set(value($event))" maxlength="255" /></label>
          <label>Teléfono<input type="tel" [value]="phone()" (input)="phone.set(value($event))" maxlength="30" /></label>
          <label>RFC<input [value]="taxId()" (input)="taxId.set(value($event))" maxlength="20" /></label>
          <label
            >Condiciones de pago<select (change)="terms.set($any(value($event)))">
              <option value="cash" [selected]="terms() === 'cash'">Contado</option>
              <option value="credit" [selected]="terms() === 'credit'">Crédito</option>
              <option value="advance" [selected]="terms() === 'advance'">Anticipo</option>
            </select></label
          >
          @if (terms() === 'credit') {
            <label>Días de crédito<input type="number" min="0" max="365" [value]="creditDays()" (input)="creditDays.set(+value($event))" /></label>
          }
        </div>
        @if (error()) {
          <p class="error" role="alert">{{ error() }}</p>
        }
        <div class="dialog-actions">
          <button type="button" class="secondary" (click)="closed.emit()">Cancelar</button>
          <button type="button" class="primary" [disabled]="busy()" (click)="save()">{{ busy() ? 'Guardando…' : 'Crear proveedor' }}</button>
        </div>
      </section>
    </div>
  `,
  styleUrl: '../../../features/products/register-concept-dialog.scss',
  styles: `.quick { z-index: 1100; }`,
})
export class QuickSupplierDialog {
  private readonly service = inject(SupplierService);
  readonly created = output<Supplier>();
  readonly closed = output<void>();

  readonly company = signal('');
  readonly contact = signal('');
  readonly email = signal('');
  readonly phone = signal('');
  readonly taxId = signal('');
  readonly terms = signal<PaymentTerms>('cash');
  readonly creditDays = signal(30);
  readonly busy = signal(false);
  readonly error = signal('');

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  save(): void {
    const email = this.email().trim().toLowerCase();
    if (this.company().trim().length < 2) return this.error.set('Escribe el nombre del proveedor.');
    if (email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) return this.error.set('El correo no es válido.');
    this.busy.set(true);
    this.error.set('');
    this.service
      .save({
        company_name: this.company().trim(), tax_id: this.taxId().replace(/\s+/g, '').toUpperCase() || null,
        contact_name: this.contact().trim() || null, email: email || null, phone: this.phone().trim() || null,
        website: null, address: null, payment_terms: this.terms(),
        credit_days: this.terms() === 'credit' ? this.creditDays() : 0, lead_time_days: null, notes: null,
      })
      .subscribe({
        next: (supplier) => {
          this.busy.set(false);
          this.created.emit(supplier);
        },
        error: (e: HttpErrorResponse | Error) => {
          this.busy.set(false);
          const message = e instanceof Error ? e.message : '';
          this.error.set(
            /TAX_ID|DUPLICATE|exists/i.test(message) || (e as HttpErrorResponse).status === 409
              ? 'Ya existe un proveedor con ese RFC: búscalo en la lista.'
              : 'No fue posible crear el proveedor.',
          );
        },
      });
  }
}
