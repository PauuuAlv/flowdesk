import { Component, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { ClientStatus, SaveClientRequest } from '../../core/models/client.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { ClientService } from '../../core/services/client.service';
import { SessionService } from '../../core/services/session.service';
import { Combobox, ComboOption } from '../../shared/ui/combobox/combobox';
import { ClientContacts } from './client-contacts';
import { ClientHistoryPanel } from './client-history';
import { DocumentsPanel } from '../../shared/ui/documents-panel/documents-panel';

@Component({
  selector: 'app-client-form-page',
  imports: [ReactiveFormsModule, RouterLink, ClientContacts, Combobox, ClientHistoryPanel, DocumentsPanel],
  templateUrl: './client-form-page.html',
  styleUrl: './client-form-page.scss',
})
export class ClientFormPage {
  protected readonly statusOptions: ComboOption[] = [
    { value: 'active', label: 'Activo' },
    { value: 'inactive', label: 'Inactivo' },
  ];
  private readonly formBuilder = inject(FormBuilder);
  private readonly clientService = inject(ClientService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);

  protected readonly clientId = this.route.snapshot.paramMap.get('clientId');
  protected readonly loading = signal(Boolean(this.clientId));
  protected readonly saving = signal(false);
  protected readonly errorMessage = signal('');
  protected readonly canEditContacts = Boolean(
    inject(SessionService).getUser()?.permissions?.includes(PERMISSIONS.clientsUpdate),
  );

  protected readonly form = this.formBuilder.nonNullable.group({
    company_name: ['', [Validators.required, Validators.minLength(2), Validators.maxLength(120)]],
    contact_name: ['', [Validators.required, Validators.minLength(2), Validators.maxLength(120)]],
    email: ['', [Validators.required, Validators.email, Validators.maxLength(255)]],
    phone: ['', [Validators.maxLength(30), Validators.pattern(/^[0-9+()\-\s.]*$/)]],
    tax_id: ['', [Validators.maxLength(20), Validators.pattern(/^[A-Za-zÑñ&0-9\s]*$/)]],
    payment_terms: ['cash' as 'cash' | 'credit' | 'advance'],
    credit_days: [0, [Validators.min(0), Validators.max(365)]],
    notes: ['', [Validators.maxLength(1000)]],
    status: ['active' as ClientStatus, Validators.required],
  });

  constructor() {
    if (this.clientId) this.loadClient(this.clientId);
  }

  protected submit(): void {
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    const value = this.form.getRawValue();
    const request: SaveClientRequest = {
      company_name: value.company_name.trim(),
      contact_name: value.contact_name.trim(),
      email: value.email.trim().toLowerCase(),
      phone: value.phone.trim() || null,
      tax_id: value.tax_id.replace(/\s+/g, '').toUpperCase() || null,
      payment_terms: value.payment_terms,
      credit_days: value.payment_terms === 'credit' ? Number(value.credit_days) || 0 : 0,
      notes: value.notes.trim() || null,
      ...(this.clientId ? { status: value.status } : {}),
    };
    this.saving.set(true);
    this.errorMessage.set('');
    this.clientService.save(request, this.clientId ?? undefined).subscribe({
      next: () => void this.router.navigate(['/panel/clientes']),
      error: (error: Error) => {
        this.saving.set(false);
        this.errorMessage.set(
          error.message === 'DUPLICATE_EMAIL'
            ? 'Ya existe un cliente con ese correo en tu empresa.'
            : 'No fue posible guardar el cliente. Intenta nuevamente.',
        );
      },
    });
  }

  /** El contacto principal se administra en la sección de contactos. */
  protected syncPrimaryContact(fullName: string): void {
    this.form.controls.contact_name.setValue(fullName);
  }

  private loadClient(clientId: string): void {
    this.clientService.get(clientId).subscribe({
      next: (client) => {
        this.form.setValue({
          company_name: client.company_name,
          contact_name: client.contact_name,
          email: client.email,
          phone: client.phone ?? '',
          tax_id: client.tax_id ?? '',
          payment_terms: client.payment_terms ?? 'cash',
          credit_days: client.credit_days ?? 0,
          notes: client.notes ?? '',
          status: client.status,
        });
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.errorMessage.set('No fue posible cargar la información del cliente.');
      },
    });
  }
}
