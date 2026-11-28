import { Component, computed, inject, input, OnInit, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';

import { CURRENCY_OPTIONS, formatMoney } from '../../core/models/currency.models';
import { Product } from '../../core/models/product.models';
import { SaveSupplierProductRequest, SupplierProduct } from '../../core/models/supplier.models';
import { ProductService } from '../../core/services/product.service';
import { SupplierService } from '../../core/services/supplier.service';
import { Combobox, ComboOption } from '../../shared/ui/combobox/combobox';
import { applyQuantityRule, quantityStep } from '../../core/validators/quantity.validator';

/** Productos que surte un proveedor y su costo de compra. */
@Component({
  selector: 'app-supplier-products',
  imports: [ReactiveFormsModule, Combobox],
  templateUrl: './supplier-products.html',
  // Mismo diseño que la sección de contactos de un cliente.
  styleUrl: '../clients/client-contacts.scss',
})
export class SupplierProducts implements OnInit {
  private readonly formBuilder = inject(FormBuilder);
  private readonly supplierService = inject(SupplierService);
  private readonly productService = inject(ProductService);

  readonly supplierId = input.required<string>();
  readonly canEdit = input(false);
  readonly defaultCurrency = input('MXN');

  protected readonly items = signal<SupplierProduct[]>([]);
  protected readonly products = signal<Product[]>([]);
  protected readonly loading = signal(true);
  protected readonly saving = signal(false);
  protected readonly errorMessage = signal('');
  protected readonly editing = signal<SupplierProduct | 'new' | null>(null);
  protected readonly itemToDelete = signal<SupplierProduct | null>(null);
  protected readonly currencyOptions = CURRENCY_OPTIONS;

  /** Solo productos y servicios activos que aún no tiene este proveedor (o el que se está editando). */
  protected readonly productOptions = computed<ComboOption[]>(() => {
    const current = this.editing();
    const editingProductId = current && current !== 'new' ? current.product_id : null;
    const taken = new Set(this.items().map((item) => item.product_id));
    return this.products()
      .filter((product) => product.id === editingProductId || (product.status === 'active' && !taken.has(product.id)))
      .map((product) => ({ value: product.id, label: product.name, hint: `${product.item_type === 'service' ? 'Servicio' : 'Producto'} · ${product.sku}` }));
  });

  protected readonly form = this.formBuilder.nonNullable.group({
    product_id: ['', Validators.required],
    supplier_sku: ['', [Validators.maxLength(60)]],
    cost: [null as number | null, [Validators.required, Validators.min(0)]],
    currency: ['MXN', Validators.required],
    lead_time_days: [null as number | null, [Validators.min(0), Validators.max(365)]],
    min_order_quantity: [null as number | null, [Validators.min(0.01)]],
    notes: ['', [Validators.maxLength(500)]],
  });

  readonly quantityStep = quantityStep;

  constructor() {
    // El pedido mínimo sigue la regla de la unidad del producto elegido.
    this.form.controls.product_id.valueChanges.subscribe(() =>
      applyQuantityRule(this.form.controls.min_order_quantity, this.selectedAllowsFractions()),
    );
  }

  /** Si la unidad del producto elegido admite fracciones. */
  protected selectedAllowsFractions(): boolean {
    const product = this.products().find((p) => p.id === this.form.controls.product_id.value);
    if (product) return product.unit_allows_fractions;
    const current = this.editing();
    return current && current !== 'new' ? current.product_allows_fractions : true;
  }

  ngOnInit(): void {
    this.load();
    if (this.canEdit()) {
      this.productService.list().subscribe({
        next: (products) => this.products.set(products),
        error: () => this.errorMessage.set('No fue posible cargar el catálogo de productos.'),
      });
    }
  }

  protected money(item: SupplierProduct): string {
    return formatMoney(item.cost, item.currency);
  }

  protected startCreate(): void {
    this.form.reset({
      product_id: '',
      supplier_sku: '',
      cost: null,
      currency: this.defaultCurrency(),
      lead_time_days: null,
      min_order_quantity: null,
      notes: '',
    });
    this.errorMessage.set('');
    this.editing.set('new');
  }

  protected startEdit(item: SupplierProduct): void {
    this.form.reset({
      product_id: item.product_id,
      supplier_sku: item.supplier_sku ?? '',
      cost: Number(item.cost),
      currency: item.currency,
      lead_time_days: item.lead_time_days,
      min_order_quantity: item.min_order_quantity === null ? null : Number(item.min_order_quantity),
      notes: item.notes ?? '',
    });
    this.errorMessage.set('');
    this.editing.set(item);
  }

  protected submit(): void {
    if (this.form.invalid) {
      this.form.markAllAsTouched();
      return;
    }
    const value = this.form.getRawValue();
    const optionalNumber = (n: number | null) => (n === null || `${n}` === '' ? null : Number(n));
    const request: SaveSupplierProductRequest = {
      product_id: value.product_id,
      supplier_sku: value.supplier_sku.trim() || null,
      cost: Number(value.cost),
      currency: value.currency,
      lead_time_days: optionalNumber(value.lead_time_days),
      min_order_quantity: optionalNumber(value.min_order_quantity),
      notes: value.notes.trim() || null,
    };
    const current = this.editing();
    const itemId = current && current !== 'new' ? current.id : undefined;
    this.saving.set(true);
    this.errorMessage.set('');
    this.supplierService.saveProduct(this.supplierId(), request, itemId).subscribe({
      next: () => {
        this.saving.set(false);
        this.editing.set(null);
        this.load();
      },
      error: (error: Error) => {
        this.saving.set(false);
        this.errorMessage.set(
          error.message === 'FRACTIONAL_QUANTITY'
            ? 'El pedido mínimo de este producto debe ser un número entero (se maneja por unidades completas).'
            : error.message === 'DUPLICATE_PRODUCT'
            ? 'Este proveedor ya tiene registrado ese producto.'
            : 'No fue posible guardar el costo. Intenta nuevamente.',
        );
      },
    });
  }

  protected confirmDelete(): void {
    const item = this.itemToDelete();
    if (!item) return;
    this.saving.set(true);
    this.supplierService.removeProduct(this.supplierId(), item.id).subscribe({
      next: () => {
        this.saving.set(false);
        this.itemToDelete.set(null);
        this.load();
      },
      error: () => {
        this.saving.set(false);
        this.itemToDelete.set(null);
        this.errorMessage.set('No fue posible quitar el producto.');
      },
    });
  }

  private load(): void {
    this.loading.set(true);
    this.supplierService.listProducts(this.supplierId()).subscribe({
      next: (items) => {
        this.items.set(items);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.errorMessage.set('No fue posible cargar los productos del proveedor.');
      },
    });
  }
}
