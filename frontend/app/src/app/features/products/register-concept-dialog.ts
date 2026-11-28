import { Component, inject, input, OnInit, output, signal } from '@angular/core';
import { forkJoin, Observable, of, switchMap } from 'rxjs';

import { CURRENCY_OPTIONS, formatMoney } from '../../core/models/currency.models';
import { Brand, MeasurementUnit, Product, ProductCategory, ProductType } from '../../core/models/product.models';
import { SupplierProduct } from '../../core/models/supplier.models';
import { ProductService } from '../../core/services/product.service';
import { SupplierService } from '../../core/services/supplier.service';
import { SessionService } from '../../core/services/session.service';
import { PERMISSIONS } from '../../core/models/permission.models';
import { CatalogQuickAdd, QuickCatalogItem, QuickCatalogKind } from '../product-catalogs/catalog-quick-add';

/** Resultado de registrar un concepto manual en el catálogo. */
export interface RegisteredConcept {
  product: Product;
  /** Costo guardado con el proveedor (solo en órdenes de compra). */
  offer: SupplierProduct | null;
}

/**
 * Diálogo para convertir un concepto manual (de una cotización o de una orden
 * de compra) en producto o servicio del catálogo, con su precio de venta. En
 * una orden de compra puede guardar además el costo con el proveedor.
 */
@Component({
  selector: 'app-register-concept-dialog',
  imports: [CatalogQuickAdd],
  templateUrl: './register-concept-dialog.html',
  styleUrl: './register-concept-dialog.scss',
})
export class RegisterConceptDialog implements OnInit {
  private readonly productService = inject(ProductService);
  private readonly supplierService = inject(SupplierService);

  /** Descripción del concepto (nombre propuesto). */
  readonly name = input.required<string>();
  readonly salePrice = input(0);
  readonly currency = input('MXN');
  /** En cotizaciones el producto debe estar en la moneda de la cotización. */
  readonly lockCurrency = input(false);
  readonly taxRate = input(16);
  /** Si viene de una orden de compra: proveedor y costo para guardarlo con él. */
  readonly supplierId = input<string | null>(null);
  readonly supplierName = input<string | null>(null);
  readonly supplierCost = input(0);
  readonly supplierSku = input<string | null>(null);

  readonly registered = output<RegisteredConcept>();
  readonly cancelled = output<void>();

  readonly currencyOptions = CURRENCY_OPTIONS;
  readonly units = signal<MeasurementUnit[]>([]);
  readonly brands = signal<Brand[]>([]);
  readonly categories = signal<ProductCategory[]>([]);
  /** Marca y categoría son opcionales, igual que en el formulario de productos. */
  readonly brandId = signal('');
  readonly categoryId = signal('');
  readonly draftName = signal('');
  readonly itemType = signal<ProductType>('product');
  readonly unitId = signal('');
  readonly price = signal(0);
  readonly draftCurrency = signal('MXN');
  readonly tax = signal(16);
  readonly linkSupplier = signal(true);
  readonly error = signal('');
  readonly saving = signal(false);
  /** Alta rápida de unidad, marca o categoría (requiere poder editar el catálogo). */
  readonly canManageCatalogs = Boolean(
    inject(SessionService).getUser()?.permissions?.includes(PERMISSIONS.productsUpdate),
  );
  readonly quickAdd = signal<QuickCatalogKind | null>(null);

  openQuickAdd(kind: QuickCatalogKind, event: Event): void {
    event.preventDefault();
    this.quickAdd.set(kind);
  }

  /** Lo recién creado queda seleccionado. */
  onQuickCreated(item: QuickCatalogItem): void {
    const kind = this.quickAdd();
    this.quickAdd.set(null);
    if (kind === 'unit') {
      const unit = item as MeasurementUnit;
      this.units.update((units) => [...units, unit]);
      if (unit.item_type !== this.itemType()) this.itemType.set(unit.item_type);
      this.unitId.set(unit.id);
    } else if (kind === 'brand') {
      this.brands.update((brands) => [...brands, item as Brand].sort((a, b) => a.name.localeCompare(b.name, 'es')));
      this.brandId.set(item.id);
    } else if (kind === 'category') {
      this.categories.update((items) => [...items, item as ProductCategory].sort((a, b) => a.name.localeCompare(b.name, 'es')));
      this.categoryId.set(item.id);
    }
  }

  ngOnInit(): void {
    this.draftName.set(this.name());
    this.price.set(this.salePrice());
    this.draftCurrency.set(this.currency());
    this.tax.set(this.taxRate());
    this.linkSupplier.set(Boolean(this.supplierId()));
    forkJoin({
      units: this.productService.units(),
      brands: this.productService.brands(),
      categories: this.productService.categories(),
    }).subscribe({
      next: ({ units, brands, categories }) => {
        this.units.set(units);
        this.brands.set(brands.filter((b) => b.is_active));
        this.categories.set(categories.filter((c) => c.is_active));
        this.unitId.set(this.defaultUnit(this.itemType()));
      },
      error: () => this.error.set('No fue posible cargar las unidades, marcas y categorías.'),
    });
  }

  unitsFor(itemType: ProductType): MeasurementUnit[] {
    return this.units().filter((u) => u.item_type === itemType && u.is_active);
  }

  changeType(itemType: ProductType): void {
    this.itemType.set(itemType);
    this.unitId.set(this.defaultUnit(itemType));
  }

  money(value: number): string {
    return formatMoney(value, this.draftCurrency());
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  confirm(): void {
    const name = this.draftName().trim();
    if (name.length < 2 || !this.unitId() || !(this.price() >= 0)) {
      this.error.set('Completa el nombre, la unidad y el precio de venta.');
      return;
    }
    this.saving.set(true);
    this.error.set('');
    const supplierId = this.supplierId();
    this.productService
      .save({
        name,
        description: null,
        category_id: this.categoryId() || null,
        item_type: this.itemType(),
        unit_id: this.unitId(),
        brand_id: this.brandId() || null,
        base_price: this.price(),
        currency: this.draftCurrency(),
        tax_rate: this.tax(),
      })
      .pipe(
        switchMap((product) => {
          const offer: Observable<SupplierProduct | null> =
            supplierId && this.linkSupplier()
              ? this.supplierService.saveProduct(supplierId, {
                  product_id: product.id,
                  supplier_sku: this.supplierSku()?.trim() || null,
                  cost: this.supplierCost(),
                  currency: this.draftCurrency(),
                  lead_time_days: null,
                  min_order_quantity: null,
                  notes: null,
                })
              : of(null);
          return forkJoin({ product: of(product), offer });
        }),
      )
      .subscribe({
        next: (result) => {
          this.saving.set(false);
          this.registered.emit(result);
        },
        error: (e: Error) => {
          this.saving.set(false);
          this.error.set(
            e.message?.startsWith('DUPLICATE_NAME:')
              ? `Ya existe un elemento con ese nombre (${e.message.split(':', 2)[1]}). Elígelo de la lista en lugar de registrarlo.`
              : 'No fue posible registrar el elemento en el catálogo.',
          );
        },
      });
  }

  /** Unidad propuesta: Pieza para productos y Servicio para servicios (si existen). */
  private defaultUnit(itemType: ProductType): string {
    const preferred = itemType === 'product' ? 'piece' : 'service';
    const units = this.unitsFor(itemType);
    return (units.find((u) => u.key === preferred) ?? units[0])?.id ?? '';
  }
}
