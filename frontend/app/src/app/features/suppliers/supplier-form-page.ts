import { Component, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { CURRENCY_OPTIONS, DEFAULT_CURRENCY } from '../../core/models/currency.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import {
  PAYMENT_TERMS_OPTIONS,
  PaymentTerms,
  SaveSupplierRequest,
  SupplierStatus,
} from '../../core/models/supplier.models';
import { SessionService } from '../../core/services/session.service';
import { SupplierService } from '../../core/services/supplier.service';
import { Combobox, ComboOption } from '../../shared/ui/combobox/combobox';
import { SupplierProducts } from './supplier-products';

@Component({
  selector: 'app-supplier-form-page',
  imports: [ReactiveFormsModule, RouterLink, Combobox, SupplierProducts],
  templateUrl: './supplier-form-page.html',
  // Mismo diseño de formulario que el de clientes.
  styleUrl: '../clients/client-form-page.scss',
})
export class SupplierFormPage {
  protected readonly statusOptions: ComboOption[] = [
    { value: 'active', label: 'Activo' },
    { value: 'inactive', label: 'Inactivo' },
  ];
  protected readonly paymentTermsOptions = PAYMENT_TERMS_OPTIONS;
  protected readonly currencyOptions = CURRENCY_OPTIONS;

  private readonly formBuilder = inject(FormBuilder);
  private readonly supplierService = inject(SupplierService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly user = inject(SessionService).getUser();

  protected readonly supplierId = this.route.snapshot.paramMap.get('supplierId');
  protected readonly loading = signal(Boolean(this.supplierId));
  protected readonly saving = signal(false);
  protected readonly errorMessage = signal('');
  protected readonly currency = signal(this.user?.tenant_currency || DEFAULT_CURRENCY);
  protected readonly canEditProducts = Boolean(
    this.user?.permissions?.includes(PERMISSIONS.suppliersUpdate),
  );

  protected readonly form = this.formBuilder.nonNullable.group({
    company_name: ['', [Validators.required, Validators.minLength(2), Validators.maxLength(120)]],
    tax_id: ['', [Validators.maxLength(20), Validators.pattern(/^[A-Za-z0-9&Ññ\s-]*$/)]],
    contact_name: ['', [Validators.maxLength(120)]],
    email: ['', [Validators.email, Validators.maxLength(255)]],
    phone: ['', [Validators.maxLength(30), Validators.pattern(/^[0-9+()\-\s.]*$/)]],
    website: ['', [Validators.maxLength(255)]],
    address: ['', [Validators.maxLength(500)]],
    payment_terms: ['cash' as PaymentTerms, Validators.required],
    credit_days: [0, [Validators.min(0), Validators.max(365)]],
    lead_time_days: [null as number | null, [Validators.min(0), Validators.max(365)]],
    currency: [this.currency(), Validators.required],
    notes: ['', [Validators.maxLength(1000)]],
    status: ['active' as SupplierStatus, Validators.required],
  });

  constructor() {
    if (this.supplierId) this.loadSupplier(this.supplierId);
  }

  protected get isCredit(): boolean {
    return this.form.controls.payment_terms.value === 'credit';
  }

  protected get creditDaysInvalid(): boolean {
    const control = this.form.controls.credit_days;
    return this.isCredit && (control.invalid || !control.value);
  }

  protected submit(): void {
    if (this.form.invalid || this.creditDaysInvalid) {
      this.form.markAllAsTouched();
      return;
    }
    const value = this.form.getRawValue();
    const clean = (text: string) => text.trim() || null;
    const request: SaveSupplierRequest = {
      company_name: value.company_name.trim(),
      tax_id: clean(value.tax_id),
      contact_name: clean(value.contact_name),
      email: clean(value.email.toLowerCase()),
      phone: clean(value.phone),
      website: clean(value.website),
      address: clean(value.address),
      payment_terms: value.payment_terms,
      credit_days: this.isCredit ? Number(value.credit_days) : 0,
      lead_time_days:
        value.lead_time_days === null || `${value.lead_time_days}` === ''
          ? null
          : Number(value.lead_time_days),
      currency: value.currency,
      notes: clean(value.notes),
      ...(this.supplierId ? { status: value.status } : {}),
    };
    this.saving.set(true);
    this.errorMessage.set('');
    this.supplierService.save(request, this.supplierId ?? undefined).subscribe({
      next: (supplier) => {
        // Al crear, se queda en la edición para poder capturar sus productos y costos.
        if (this.supplierId) void this.router.navigate(['/panel/proveedores']);
        else void this.router.navigate(['/panel/proveedores', supplier.id, 'editar']);
      },
      error: (error: Error) => {
        this.saving.set(false);
        this.errorMessage.set(
          error.message === 'DUPLICATE_TAX_ID'
            ? 'Ya existe un proveedor con ese RFC en tu empresa.'
            : 'No fue posible guardar el proveedor. Intenta nuevamente.',
        );
      },
    });
  }

  private loadSupplier(supplierId: string): void {
    this.supplierService.get(supplierId).subscribe({
      next: (supplier) => {
        this.currency.set(supplier.currency);
        this.form.setValue({
          company_name: supplier.company_name,
          tax_id: supplier.tax_id ?? '',
          contact_name: supplier.contact_name ?? '',
          email: supplier.email ?? '',
          phone: supplier.phone ?? '',
          website: supplier.website ?? '',
          address: supplier.address ?? '',
          payment_terms: supplier.payment_terms,
          credit_days: supplier.credit_days,
          lead_time_days: supplier.lead_time_days,
          currency: supplier.currency,
          notes: supplier.notes ?? '',
          status: supplier.status,
        });
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.errorMessage.set('No fue posible cargar la información del proveedor.');
      },
    });
  }
}
