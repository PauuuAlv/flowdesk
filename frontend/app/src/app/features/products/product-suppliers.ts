import { Component, computed, inject, input, OnInit, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { forkJoin, Observable, of } from 'rxjs';

import { CURRENCY_OPTIONS, formatMoney } from '../../core/models/currency.models';
import { SaveSupplierProductRequest, Supplier, SupplierProduct } from '../../core/models/supplier.models';
import { SupplierService } from '../../core/services/supplier.service';
import { Combobox, ComboOption } from '../../shared/ui/combobox/combobox';
import { applyQuantityRule, quantityStep } from '../../core/validators/quantity.validator';

/** Proveedor ligado al elemento (guardado o, al crear, pendiente de guardar). */
interface LinkRow {
  id: string | null;
  supplier_id: string;
  supplier_name: string;
  supplier_status: string;
  /** Días reales de entrega (los del costo o los generales del proveedor), si se conocen. */
  effective_lead_time_days: number | null;
  request: SaveSupplierProductRequest;
}

/**
 * Proveedores de un producto o servicio. Es opcional: puede no tener ninguno o
 * tener varios, cada uno con su propio costo.
 *
 * - Editando (productId con valor): cada cambio se guarda de inmediato.
 * - Creando (productId nulo): se arma la lista en memoria y el formulario del
 *   producto llama a `persist()` después de crearlo.
 */
@Component({
  selector: 'app-product-suppliers',
  imports: [ReactiveFormsModule, Combobox],
  templateUrl: './product-suppliers.html',
  // Mismo diseño que la sección de contactos de un cliente.
  styleUrl: '../clients/client-contacts.scss',
})
export class ProductSuppliers implements OnInit {
  private readonly formBuilder = inject(FormBuilder);
  private readonly supplierService = inject(SupplierService);

  readonly productId = input<string | null>(null);
  readonly canEdit = input(false);
  readonly defaultCurrency = input('MXN');
  /** "producto" o "servicio", para los textos. */
  readonly noun = input('producto');
  /** Si la unidad del elemento admite fracciones (regla del pedido mínimo). */
  readonly allowsFractions = input(true);
  readonly quantityStep = quantityStep;

  protected readonly rows = signal<LinkRow[]>([]);
  protected readonly suppliers = signal<Supplier[]>([]);
  protected readonly loading = signal(false);
  protected readonly saving = signal(false);
  protected readonly errorMessage = signal('');
  protected readonly editing = signal<LinkRow | 'new' | null>(null);
  protected readonly rowToDelete = signal<LinkRow | null>(null);
  protected readonly currencyOptions = CURRENCY_OPTIONS;

  /** Proveedores activos que aún no están ligados (o el de la fila que se edita). */
  protected readonly supplierOptions = computed<ComboOption[]>(() => {
    const current = this.editing();
    const editingSupplierId = current && current !== 'new' ? current.supplier_id : null;
    const taken = new Set(this.rows().map((row) => row.supplier_id));
    return this.suppliers()
      .filter((s) => s.id === editingSupplierId || (s.status === 'active' && !taken.has(s.id)))
      .map((s) => ({ value: s.id, label: s.company_name, hint: s.tax_id ?? undefined }));
  });

  protected readonly form = this.formBuilder.nonNullable.group({
    supplier_id: ['', Validators.required],
    cost: [null as number | null, [Validators.required, Validators.min(0)]],
    currency: ['MXN', Validators.required],
    supplier_sku: ['', [Validators.maxLength(60)]],
    lead_time_days: [null as number | null, [Validators.min(0), Validators.max(365)]],
    min_order_quantity: [null as number | null, [Validators.min(0.01)]],
    notes: ['', [Validators.maxLength(500)]],
  });

  ngOnInit(): void {
    if (this.productId()) this.load();
    if (this.canEdit()) {
      this.supplierService.list().subscribe({
        next: (suppliers) => this.suppliers.set(suppliers),
        error: () => this.errorMessage.set('No fue posible cargar los proveedores.'),
      });
    }
  }

  /** Guarda los proveedores capturados mientras se creaba el elemento. */
  persist(productId: string): Observable<unknown> {
    const pending = this.rows().filter((row) => row.id === null);
    if (!pending.length) return of(null);
    return forkJoin(
      pending.map((row) =>
        this.supplierService.saveProduct(row.supplier_id, { ...row.request, product_id: productId }),
      ),
    );
  }

  protected money(row: LinkRow): string {
    return formatMoney(row.request.cost, row.request.currency);
  }

  protected leadTime(row: LinkRow): string {
    const days = row.request.lead_time_days ?? row.effective_lead_time_days;
    if (days === null) return row.id ? 'sin definir' : 'la general del proveedor';
    return days === 1 ? '1 día' : `${days} días`;
  }

  protected startCreate(): void {
    this.form.reset({
      supplier_id: '',
      cost: null,
      currency: this.defaultCurrency(),
      supplier_sku: '',
      lead_time_days: null,
      min_order_quantity: null,
      notes: '',
    });
    this.form.controls.supplier_id.enable();
    applyQuantityRule(this.form.controls.min_order_quantity, this.allowsFractions());
    this.errorMessage.set('');
    this.editing.set('new');
  }

  protected startEdit(row: LinkRow): void {
    this.form.reset({
      supplier_id: row.supplier_id,
      cost: Number(row.request.cost),
      currency: row.request.currency ?? this.defaultCurrency(),
      supplier_sku: row.request.supplier_sku ?? '',
      lead_time_days: row.request.lead_time_days,
      min_order_quantity: row.request.min_order_quantity,
      notes: row.request.notes ?? '',
    });
    // El costo pertenece a ese proveedor: para cambiar de proveedor se quita y se agrega otro.
    this.form.controls.supplier_id.disable();
    applyQuantityRule(this.form.controls.min_order_quantity, this.allowsFractions());
    this.errorMessage.set('');
    this.editing.set(row);
  }

  /** Su propio "submit": vive dentro del formulario del producto, así que no usa <form>. */
  protected save(event?: Event): void {
    // Enter nunca debe enviar el formulario del producto.
    event?.preventDefault();
    // Enter dentro de un combo solo elige la opción; no guarda la fila.
    if (event && (event.target as HTMLElement | null)?.closest('app-combobox')) return;
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    const value = this.form.getRawValue();
    const optionalNumber = (n: number | null) => (n === null || `${n}` === '' ? null : Number(n));
    const request: SaveSupplierProductRequest = {
      product_id: this.productId() ?? '',
      supplier_sku: value.supplier_sku.trim() || null,
      cost: Number(value.cost),
      currency: value.currency,
      lead_time_days: optionalNumber(value.lead_time_days),
      min_order_quantity: optionalNumber(value.min_order_quantity),
      notes: value.notes.trim() || null,
    };
    const current = this.editing();
    const supplier = this.suppliers().find((s) => s.id === value.supplier_id);
    const row: LinkRow = {
      id: current && current !== 'new' ? current.id : null,
      supplier_id: value.supplier_id,
      supplier_name: supplier?.company_name ?? (current !== 'new' && current ? current.supplier_name : ''),
      supplier_status: supplier?.status ?? 'active',
      effective_lead_time_days: request.lead_time_days ?? supplier?.lead_time_days ?? null,
      request,
    };

    if (!this.productId()) {
      // Creando: solo se guarda en memoria.
      this.rows.update((rows) =>
        current && current !== 'new'
          ? rows.map((item) => (item === current ? row : item))
          : [...rows, row],
      );
      this.editing.set(null);
      return;
    }

    this.saving.set(true);
    this.errorMessage.set('');
    this.supplierService.saveProduct(row.supplier_id, request, row.id ?? undefined).subscribe({
      next: () => {
        this.saving.set(false);
        this.editing.set(null);
        this.load();
      },
      error: (error: Error) => {
        this.saving.set(false);
        this.errorMessage.set(
          error.message === 'FRACTIONAL_QUANTITY'
            ? `El pedido mínimo debe ser un número entero: este ${this.noun()} se maneja por unidades completas.`
            : error.message === 'DUPLICATE_PRODUCT'
            ? `Ese proveedor ya tiene registrado este ${this.noun()}.`
            : 'No fue posible guardar el proveedor. Intenta nuevamente.',
        );
      },
    });
  }

  protected confirmDelete(): void {
    const row = this.rowToDelete();
    if (!row) return;
    if (row.id === null) {
      this.rows.update((rows) => rows.filter((item) => item !== row));
      this.rowToDelete.set(null);
      return;
    }
    this.saving.set(true);
    this.supplierService.removeProduct(row.supplier_id, row.id).subscribe({
      next: () => {
        this.saving.set(false);
        this.rowToDelete.set(null);
        this.load();
      },
      error: () => {
        this.saving.set(false);
        this.rowToDelete.set(null);
        this.errorMessage.set('No fue posible quitar el proveedor.');
      },
    });
  }

  private load(): void {
    const productId = this.productId();
    if (!productId) return;
    this.loading.set(true);
    this.supplierService.listForProduct(productId).subscribe({
      next: (items) => {
        this.rows.set(items.map((item) => this.toRow(item)));
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.errorMessage.set('No fue posible cargar los proveedores.');
      },
    });
  }

  private toRow(item: SupplierProduct): LinkRow {
    return {
      id: item.id,
      supplier_id: item.supplier_id,
      supplier_name: item.supplier_name,
      supplier_status: item.supplier_status,
      effective_lead_time_days: item.effective_lead_time_days,
      request: {
        product_id: item.product_id,
        supplier_sku: item.supplier_sku,
        cost: Number(item.cost),
        currency: item.currency,
        lead_time_days: item.lead_time_days,
        min_order_quantity: item.min_order_quantity === null ? null : Number(item.min_order_quantity),
        notes: item.notes,
      },
    };
  }
}
