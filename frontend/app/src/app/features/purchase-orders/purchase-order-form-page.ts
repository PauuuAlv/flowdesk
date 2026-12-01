import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { AbstractControl, FormArray, FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { forkJoin } from 'rxjs';

import { CURRENCY_OPTIONS, DEFAULT_CURRENCY, formatMoney } from '../../core/models/currency.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { QuickSupplierDialog } from '../../shared/ui/quick-supplier-dialog/quick-supplier-dialog';
import { Product } from '../../core/models/product.models';
import { SavePurchaseOrderRequest } from '../../core/models/purchase-order.models';
import { Quote, QuoteItem } from '../../core/models/quote.models';
import { Supplier, SupplierProduct } from '../../core/models/supplier.models';
import { ProductService } from '../../core/services/product.service';
import { PurchaseOrderService } from '../../core/services/purchase-order.service';
import { QuoteService } from '../../core/services/quote.service';
import { SessionService } from '../../core/services/session.service';
import { SupplierService } from '../../core/services/supplier.service';
import {
  applyQuantityRule,
  fractionalQuantityMessage,
  quantityMin,
  quantityStep,
} from '../../core/validators/quantity.validator';
import { Combobox, ComboOption } from '../../shared/ui/combobox/combobox';
import { ManualConcept, ManualConceptsReview } from '../products/manual-concepts-review';
import { RegisterConceptDialog, RegisteredConcept } from '../products/register-concept-dialog';

/** Fecha local (no UTC): de noche en México, toISOString() ya daría el día siguiente. */
function today(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
}

function addDays(isoDate: string, days: number): string {
  const date = new Date(`${isoDate}T12:00:00`);
  date.setDate(date.getDate() + days);
  return date.toISOString().slice(0, 10);
}

/** Algún elemento de `wanted` está en `available`. */
function intersects(available: Set<string>, wanted: Iterable<string>): boolean {
  for (const value of wanted) if (available.has(value)) return true;
  return false;
}

/** Todos los elementos de `wanted` están en `available`. */
function containsAll(available: Set<string>, wanted: string[]): boolean {
  return wanted.every((value) => available.has(value));
}

type RowControl = AbstractControl;

/**
 * Formulario de orden de compra. Proveedor, cotización y productos se filtran
 * entre sí:
 * - Con proveedor: cotizaciones que incluyen algo que él surte y solo sus productos.
 * - Con cotización: solo sus productos y los proveedores que surten alguno.
 * - Con productos elegidos: cotizaciones que los incluyen todos y proveedores
 *   que los surten todos.
 * Siempre se puede trabajar sin cotización y con conceptos manuales; un
 * concepto manual se puede registrar como producto o servicio del catálogo.
 */
@Component({
  selector: 'app-purchase-order-form-page',
  imports: [ReactiveFormsModule, RouterLink, Combobox, RegisterConceptDialog, ManualConceptsReview, QuickSupplierDialog],
  templateUrl: './purchase-order-form-page.html',
  // Mismo diseño que el formulario de cotizaciones, más notas por concepto y el diálogo.
  styleUrls: ['../quotes/quote-form-page.scss', './purchase-order-form-page.scss'],
})
export class PurchaseOrderFormPage {
  private readonly fb = inject(FormBuilder);
  private readonly service = inject(PurchaseOrderService);
  private readonly supplierService = inject(SupplierService);
  private readonly productService = inject(ProductService);
  private readonly quoteService = inject(QuoteService);
  private readonly route = inject(ActivatedRoute);
  private readonly router = inject(Router);
  private readonly user = inject(SessionService).getUser();

  readonly id = this.route.snapshot.paramMap.get('orderId');
  readonly suppliers = signal<Supplier[]>([]);
  /** Alta rápida de proveedor sin salir de la orden. */
  readonly quickSupplier = signal(false);
  supplierCreated(supplier: Supplier): void {
    this.suppliers.update((rows) => [...rows, supplier].sort((a, b) => a.company_name.localeCompare(b.company_name, 'es')));
    this.quickSupplier.set(false);
    this.form.controls.supplier_id.setValue(supplier.id);
  }
  readonly products = signal<Product[]>([]);
  readonly quotes = signal<Quote[]>([]);
  /** Qué proveedor surte qué producto y a qué costo (proveedores activos). */
  readonly offers = signal<SupplierProduct[]>([]);
  readonly currency = signal<string>(DEFAULT_CURRENCY);
  readonly loading = signal(true);
  readonly saving = signal(false);
  readonly error = signal('');
  readonly notice = signal('');
  readonly currencyOptions = CURRENCY_OPTIONS;
  readonly quantityStep = quantityStep;
  readonly quantityMin = quantityMin;
  readonly canRegisterProducts = this.has(PERMISSIONS.productsCreate);
  readonly canCreateSuppliers = this.has(PERMISSIONS.suppliersCreate);
  readonly canLinkSuppliers = this.has(PERMISSIONS.suppliersUpdate);

  // Selección actual como señales, para que los filtros se recalculen solos.
  readonly supplierId = signal('');
  readonly quoteId = signal('');
  /** Productos del catálogo elegidos en los conceptos. */
  readonly chosenProducts = signal<string[]>([]);

  /** Concepto que se está registrando en el catálogo (posición en el formulario). */
  readonly registerIndex = signal<number | null>(null);
  /** Revisión de conceptos manuales al guardar (ofrece registrarlos en el catálogo). */
  readonly reviewManual = signal(false);
  /** El registro se abrió desde la revisión: al terminar se vuelve a ella o se guarda. */
  private registerFromReview = false;
  /** El usuario ya decidió guardar los conceptos manuales tal cual. */
  private skipManualReview = false;

  readonly form = this.fb.nonNullable.group({
    supplier_id: ['', Validators.required],
    quote_id: [''],
    issue_date: [today(), Validators.required],
    expected_date: [''],
    currency: [DEFAULT_CURRENCY as string, Validators.required],
    notes: ['', Validators.maxLength(1000)],
    items: this.fb.array([this.item()]),
  });

  // --- Relaciones -----------------------------------------------------------

  /** proveedor → productos que surte */
  private readonly productsBySupplier = computed(() => {
    const map = new Map<string, Set<string>>();
    for (const offer of this.offers()) {
      if (!map.has(offer.supplier_id)) map.set(offer.supplier_id, new Set());
      map.get(offer.supplier_id)!.add(offer.product_id);
    }
    return map;
  });

  private readonly acceptedQuotes = computed(() => this.quotes().filter((q) => q.status === 'accepted'));

  /** cotización → productos del catálogo que incluye */
  private readonly productsByQuote = computed(() => {
    const map = new Map<string, Set<string>>();
    for (const quote of this.acceptedQuotes()) {
      map.set(quote.id, new Set(quote.items.map((x) => x.product_id).filter((x): x is string => Boolean(x))));
    }
    return map;
  });

  private readonly selectedQuote = computed(() => this.quotes().find((q) => q.id === this.quoteId()) ?? null);

  /** Productos que surte el proveedor elegido (null = sin proveedor elegido). */
  private readonly supplierProducts = computed(() => {
    const id = this.supplierId();
    return id ? (this.productsBySupplier().get(id) ?? new Set<string>()) : null;
  });

  // --- Opciones filtradas -----------------------------------------------------

  readonly supplierOptions = computed<ComboOption[]>(() => {
    const current = this.supplierId();
    const quoteProducts = this.quoteId() ? this.productsByQuote().get(this.quoteId()) : null;
    const chosen = this.chosenProducts();
    return this.suppliers()
      .filter((s) => {
        if (s.id === current) return true;
        if (s.status !== 'active') return false;
        const carries = this.productsBySupplier().get(s.id) ?? new Set<string>();
        if (quoteProducts && quoteProducts.size && !intersects(carries, quoteProducts)) return false;
        return !chosen.length || containsAll(carries, chosen);
      })
      .map((s) => {
        const count = this.productsBySupplier().get(s.id)?.size ?? 0;
        return { value: s.id, label: s.company_name, hint: count ? `${count} producto${count === 1 ? '' : 's'}` : 'Sin productos ligados' };
      });
  });

  readonly quoteOptions = computed<ComboOption[]>(() => {
    const current = this.quoteId();
    const supplierProducts = this.supplierProducts();
    const chosen = this.chosenProducts();
    return [
      { value: '', label: 'Sin cotización' },
      ...this.acceptedQuotes()
        .filter((q) => {
          if (q.id === current) return true;
          const products = this.productsByQuote().get(q.id) ?? new Set<string>();
          if (supplierProducts && !intersects(supplierProducts, products)) return false;
          return !chosen.length || containsAll(products, chosen);
        })
        .map((q) => ({ value: q.id, label: q.folio, hint: q.client_name })),
    ];
  });

  /** Productos que se ofrecen en los conceptos según proveedor y cotización. */
  private readonly availableProducts = computed(() => {
    let products = this.products();
    const quoteProducts = this.quoteId() ? this.productsByQuote().get(this.quoteId()) : null;
    if (quoteProducts) products = products.filter((p) => quoteProducts.has(p.id));
    const supplierProducts = this.supplierProducts();
    // Si el proveedor aún no tiene productos ligados, se ofrece el catálogo completo.
    if (supplierProducts && supplierProducts.size) products = products.filter((p) => supplierProducts.has(p.id));
    return [...products].sort((a, b) => a.name.localeCompare(b.name, 'es'));
  });

  /** Mensaje bajo los filtros para explicar qué se está mostrando. */
  readonly filterHint = computed(() => {
    const parts: string[] = [];
    if (this.supplierId()) {
      const size = this.supplierProducts()?.size ?? 0;
      parts.push(size ? 'solo los productos de este proveedor' : 'el catálogo completo (el proveedor aún no tiene productos ligados)');
    }
    if (this.quoteId()) parts.push('solo los productos de la cotización');
    if (this.chosenProducts().length && !this.supplierId()) parts.push('proveedores y cotizaciones que incluyen los productos elegidos');
    if (this.supplierOptions().length <= (this.supplierId() ? 1 : 0) && (this.quoteId() || this.chosenProducts().length)) {
      parts.push('ningún otro proveedor surte esos productos');
    }
    return parts.length ? `Mostrando ${parts.join('; ')}.` : '';
  });

  /** Conceptos de la cotización que aún no están en la orden (para cargarlos de una vez). */
  readonly pendingQuoteItems = computed<QuoteItem[]>(() => {
    const quote = this.selectedQuote();
    if (!quote) return [];
    const supplierProducts = this.supplierProducts();
    const chosen = new Set(this.chosenProducts());
    return quote.items.filter(
      (x) =>
        x.product_id &&
        !chosen.has(x.product_id) &&
        (!supplierProducts || !supplierProducts.size || supplierProducts.has(x.product_id)),
    );
  });

  get items(): FormArray {
    return this.form.controls.items as FormArray;
  }

  get subtotal(): number {
    return this.items.controls.reduce((total, row) => total + this.rowAmount(row), 0);
  }

  get tax(): number {
    return this.items.controls.reduce(
      (total, row) => total + (this.rowAmount(row) * Number(row.get('tax_rate')?.value || 0)) / 100,
      0,
    );
  }

  /** Mientras se carga una orden existente no se recalculan costos. */
  private loadingOrder = false;

  constructor() {
    forkJoin({
      suppliers: this.supplierService.list(),
      products: this.productService.list(),
      quotes: this.quoteService.list(),
      offers: this.supplierService.offers(),
    }).subscribe({
      next: ({ suppliers, products, quotes, offers }) => {
        this.suppliers.set(suppliers);
        this.products.set(products.filter((p) => p.status === 'active'));
        this.quotes.set(quotes);
        this.offers.set(offers);
        if (this.id) this.load(this.id);
        else {
          this.prefillShortages();
          this.loading.set(false);
        }
      },
      error: () => this.fail(),
    });
    this.form.controls.currency.valueChanges.subscribe((code) => this.currency.set(code));
    this.form.controls.supplier_id.valueChanges.subscribe((supplierId) => this.onSupplierChange(supplierId));
    this.form.controls.quote_id.valueChanges.subscribe((quoteId) => this.quoteId.set(quoteId));
    this.items.valueChanges.subscribe(() => this.syncChosenProducts());
  }

  // --- Conceptos --------------------------------------------------------------

  item(values: Partial<Record<string, unknown>> = {}) {
    return this.fb.nonNullable.group({
      product_id: [(values['product_id'] as string) ?? ''],
      // Partida de la cotización que surte este concepto (para la utilidad).
      quote_item_id: [(values['quote_item_id'] as string) ?? ''],
      description: [
        (values['description'] as string) ?? '',
        [Validators.required, Validators.minLength(2), Validators.maxLength(240)],
      ],
      supplier_sku: [(values['supplier_sku'] as string) ?? ''],
      quantity: [Number(values['quantity'] ?? 1), [Validators.required, Validators.min(0.01)]],
      unit_cost: [Number(values['unit_cost'] ?? 0), [Validators.required, Validators.min(0)]],
      tax_rate: [Number(values['tax_rate'] ?? 16), [Validators.required, Validators.min(0), Validators.max(100)]],
    });
  }

  add(): void {
    this.items.push(this.item());
  }

  /** Quita el concepto; si es el único, limpia sus campos (y los filtros que dependen de él). */
  remove(index: number): void {
    if (this.items.length > 1) this.items.removeAt(index);
    else this.items.setControl(0, this.item());
    this.items.markAsDirty();
  }

  rowAmount(row: RowControl): number {
    return Number(row.get('quantity')?.value || 0) * Number(row.get('unit_cost')?.value || 0);
  }

  rowProduct(row: RowControl): Product | null {
    const productId = row.get('product_id')?.value;
    return productId ? (this.products().find((p) => p.id === productId) ?? null) : null;
  }

  /** Un concepto del catálogo sigue la regla de su unidad; uno manual admite decimales. */
  rowAllowsFractions(row: RowControl): boolean {
    return this.rowProduct(row)?.unit_allows_fractions ?? true;
  }

  /** Opciones de producto de un concepto (incluye siempre el que ya tiene elegido). */
  productOptionsFor(row: RowControl): ComboOption[] {
    const current = this.rowProduct(row);
    const list = this.availableProducts();
    const products = current && !list.some((p) => p.id === current.id) ? [current, ...list] : list;
    return [
      { value: '', label: 'Concepto manual' },
      ...products.map((p) => ({ value: p.id, label: p.name, hint: this.productHint(p) })),
    ];
  }

  /** Costo con el proveedor elegido y precio de venta del catálogo. */
  private productHint(product: Product): string {
    const offer = this.offerFor(product.id);
    const sale = `Venta ${formatMoney(product.base_price, product.currency)}`;
    return offer ? `Costo ${formatMoney(offer.cost, offer.currency)} · ${sale}` : sale;
  }

  private offerFor(productId: string, supplierId = this.supplierId()): SupplierProduct | undefined {
    if (!supplierId) return undefined;
    return this.offers().find((o) => o.supplier_id === supplierId && o.product_id === productId);
  }

  /** Nota bajo el concepto: precio de venta, costo y margen. */
  rowNote(row: RowControl): { text: string; warn: boolean } | null {
    const product = this.rowProduct(row);
    if (!product) return null;
    const sale = Number(product.base_price);
    const cost = Number(row.get('unit_cost')?.value || 0);
    const parts = [`Precio de venta ${formatMoney(sale, product.currency)}`];
    const offer = this.offerFor(product.id);
    if (this.supplierId() && !offer) {
      return { text: `${parts[0]} · Sin costo registrado con este proveedor.`, warn: true };
    }
    if (cost > 0 && sale > 0 && product.currency === this.currency()) {
      const margin = ((sale - cost) / sale) * 100;
      parts.push(`Margen ${margin.toFixed(1)}%`);
      return { text: parts.join(' · '), warn: margin < 0 };
    }
    return { text: parts.join(' · '), warn: false };
  }

  /** Al elegir un producto: descripción, IVA, costo con el proveedor y, si hay cotización, su partida. */
  selectProduct(index: number, productId: string): void {
    const row = this.items.at(index);
    const product = this.products().find((p) => p.id === productId);
    applyQuantityRule(row.get('quantity')!, product ? product.unit_allows_fractions : true);
    if (!product) {
      row.patchValue({ quote_item_id: '' });
      return;
    }
    const offer = this.offerFor(product.id);
    const quoteItem = this.selectedQuote()?.items.find((x) => x.product_id === product.id);
    row.patchValue({
      product_id: product.id,
      description: product.name,
      supplier_sku: offer?.supplier_sku ?? '',
      unit_cost: offer ? Number(offer.cost) : 0,
      tax_rate: Number(product.tax_rate),
      quote_item_id: quoteItem?.id ?? '',
      ...(quoteItem ? { quantity: Number(quoteItem.quantity) } : {}),
    });
  }

  /** Agrega de una vez los conceptos de la cotización que surte el proveedor. */
  loadQuoteItems(): void {
    const pending = this.pendingQuoteItems();
    if (!pending.length) return;
    // Si solo hay un concepto vacío, se reemplaza.
    if (this.items.length === 1 && !this.items.at(0).get('product_id')?.value && !this.items.at(0).get('description')?.value) {
      this.items.clear();
    }
    for (const quoteItem of pending) this.items.push(this.quoteRow(quoteItem, Number(quoteItem.quantity)));
    this.notice.set(`Se agregaron ${pending.length} concepto${pending.length === 1 ? '' : 's'} de la cotización.`);
  }

  /** Concepto de la orden a partir de una partida de la cotización. */
  private quoteRow(quoteItem: QuoteItem, quantity: number) {
    const product = this.products().find((p) => p.id === quoteItem.product_id);
    const offer = this.offerFor(quoteItem.product_id!);
    const row = this.item({
      product_id: quoteItem.product_id,
      quote_item_id: quoteItem.id,
      description: quoteItem.description,
      supplier_sku: offer?.supplier_sku ?? '',
      quantity,
      unit_cost: offer ? Number(offer.cost) : 0,
      tax_rate: product ? Number(product.tax_rate) : 16,
    });
    applyQuantityRule(row.controls.quantity, product?.unit_allows_fractions ?? true);
    return row;
  }

  /**
   * Desde Entregas: `?cotizacion=<id>&faltantes=<partida>:<cantidad>,…` precarga la
   * orden con lo que falta en existencia para surtir esa cotización.
   */
  private prefillShortages(): void {
    const params = this.route.snapshot.queryParamMap;
    const quote = this.quotes().find((q) => q.id === params.get('cotizacion'));
    const missing = new Map<string, number>();
    for (const pair of (params.get('faltantes') ?? '').split(',')) {
      const [itemId, quantity] = pair.split(':');
      if (itemId && Number(quantity) > 0) missing.set(itemId, Number(quantity));
    }
    if (!quote || !missing.size) return;
    const rows = quote.items.filter((x) => x.product_id && missing.has(x.id));
    if (!rows.length) return;
    this.form.controls.quote_id.setValue(quote.id);
    this.items.clear();
    for (const quoteItem of rows) this.items.push(this.quoteRow(quoteItem, missing.get(quoteItem.id)!));
    this.notice.set(
      `Se agregaron ${rows.length} concepto${rows.length === 1 ? '' : 's'} que faltan en existencia para la entrega. Elige el proveedor.`,
    );
  }

  // --- Registrar un concepto manual en el catálogo -----------------------------
  // (diálogos compartidos con cotizaciones: RegisterConceptDialog y ManualConceptsReview)

  /** Conceptos manuales (sin producto) con descripción capturada. */
  manualRows(): ManualConcept[] {
    return this.items.controls
      .map((row, index) => ({ row, index }))
      .filter(({ row }) => !row.get('product_id')?.value && String(row.get('description')?.value ?? '').trim().length >= 2)
      .map(({ row, index }) => ({
        index,
        description: String(row.get('description')?.value).trim(),
        detail: `Costo ${formatMoney(Number(row.get('unit_cost')?.value || 0), this.currency())}`,
      }));
  }

  /** Datos del concepto que se está registrando (para el diálogo). */
  registerRow(): { name: string; cost: number; sku: string | null; taxRate: number } | null {
    const index = this.registerIndex();
    if (index === null) return null;
    const row = this.items.at(index);
    return {
      name: String(row.get('description')?.value ?? '').trim(),
      cost: Number(row.get('unit_cost')?.value || 0),
      sku: String(row.get('supplier_sku')?.value ?? '').trim() || null,
      taxRate: Number(row.get('tax_rate')?.value ?? 16),
    };
  }

  supplierName(): string | null {
    return this.suppliers().find((s) => s.id === this.supplierId())?.company_name ?? null;
  }

  openRegister(index: number): void {
    const row = this.items.at(index);
    if (String(row.get('description')?.value ?? '').trim().length < 2) {
      row.get('description')?.markAsTouched();
      this.error.set('Escribe la descripción del concepto antes de registrarlo en el catálogo.');
      return;
    }
    this.registerIndex.set(index);
  }

  registerFromList(index: number): void {
    this.reviewManual.set(false);
    this.registerFromReview = true;
    this.openRegister(index);
  }

  saveKeepingManual(): void {
    this.reviewManual.set(false);
    this.skipManualReview = true;
    this.submit();
  }

  cancelRegister(): void {
    this.registerIndex.set(null);
    if (this.registerFromReview) {
      this.registerFromReview = false;
      this.reviewManual.set(true);
    }
  }

  onRegistered({ product, offer }: RegisteredConcept): void {
    const index = this.registerIndex();
    this.registerIndex.set(null);
    if (index === null) return;
    const row = this.items.at(index);
    this.products.update((items) => [...items, product]);
    if (offer) this.offers.update((items) => [...items, offer]);
    row.patchValue({ product_id: product.id, description: product.name });
    applyQuantityRule(row.get('quantity')!, product.unit_allows_fractions);
    this.notice.set(
      `«${product.name}» se registró como ${product.item_type === 'product' ? 'producto' : 'servicio'} (${product.sku})` +
        (offer ? ' y se guardó su costo con este proveedor.' : '.'),
    );
    // Desde la revisión al guardar: sigue con el siguiente concepto manual o guarda la orden.
    if (this.registerFromReview) {
      this.registerFromReview = false;
      if (this.manualRows().length) this.reviewManual.set(true);
      else this.submit();
    }
  }

  // --- Guardar --------------------------------------------------------------------

  money(value: number): string {
    return formatMoney(value, this.currency());
  }

  submit(): void {
    const value = this.form.getRawValue();
    if (this.form.invalid || (value.expected_date && value.expected_date < value.issue_date)) {
      this.form.markAllAsTouched();
      const fractional = this.items.controls.find((row) => row.get('quantity')?.hasError('wholeNumber'));
      const product = fractional ? this.rowProduct(fractional) : null;
      this.error.set(
        product
          ? `«${product.name}» se maneja por ${product.unit_name.toLowerCase()} completa: la cantidad debe ser un número entero.`
          : 'Revisa el proveedor, las fechas y los conceptos.',
      );
      return;
    }
    // Antes de guardar, ofrece registrar los conceptos manuales en el catálogo.
    if (!this.skipManualReview && this.canRegisterProducts && this.manualRows().length) {
      this.reviewManual.set(true);
      return;
    }
    this.skipManualReview = false;
    const body: SavePurchaseOrderRequest = {
      supplier_id: value.supplier_id,
      quote_id: value.quote_id || null,
      issue_date: value.issue_date,
      expected_date: value.expected_date || null,
      currency: value.currency,
      notes: value.notes.trim() || null,
      items: value.items.map((x) => ({
        product_id: x.product_id || null,
        // La partida solo cuenta si sigue ligada a la misma cotización y producto.
        quote_item_id: value.quote_id && x.product_id ? x.quote_item_id || null : null,
        description: x.description.trim(),
        supplier_sku: x.supplier_sku.trim() || null,
        quantity: Number(x.quantity),
        unit_cost: Number(x.unit_cost),
        tax_rate: Number(x.tax_rate),
      })),
    };
    this.saving.set(true);
    this.error.set('');
    this.service.save(body, this.id ?? undefined).subscribe({
      next: (order) => void this.router.navigate(['/panel/ordenes-compra', order.id]),
      error: (e: HttpErrorResponse) => {
        this.saving.set(false);
        const detail = e.error?.detail;
        this.error.set(
          fractionalQuantityMessage(e) ??
            (detail === 'Supplier is inactive'
              ? 'El proveedor está inactivo; reactívalo o elige otro.'
              : detail === 'Only accepted quotes can originate purchase orders'
                ? 'Solo se pueden ligar cotizaciones aceptadas.'
                : detail === 'Quote item does not belong to the quote'
                  ? 'Un concepto quedó ligado a otra cotización; vuelve a elegir su producto.'
                  : detail === 'Only draft purchase orders can be edited'
                    ? 'La orden ya no está en borrador y no se puede editar.'
                    : 'No fue posible guardar la orden de compra.'),
        );
      },
    });
  }

  // --- Internos -------------------------------------------------------------------

  private syncChosenProducts(): void {
    const ids = this.items.controls
      .map((row) => String(row.get('product_id')?.value ?? ''))
      .filter(Boolean);
    const current = this.chosenProducts();
    const unique = [...new Set(ids)];
    if (unique.length !== current.length || unique.some((id, i) => id !== current[i])) this.chosenProducts.set(unique);
  }

  /**
   * Al cambiar de proveedor: en una orden nueva adopta su moneda y tiempo de
   * entrega, y los conceptos del catálogo toman el costo registrado con él.
   */
  private onSupplierChange(supplierId: string): void {
    this.supplierId.set(supplierId);
    if (this.loadingOrder || !supplierId) return;
    let repriced = 0;
    for (const row of this.items.controls) {
      const productId = row.get('product_id')?.value;
      const offer = productId ? this.offerFor(productId, supplierId) : undefined;
      if (offer) {
        row.patchValue({ unit_cost: Number(offer.cost), supplier_sku: offer.supplier_sku ?? '' });
        repriced++;
      }
    }
    if (repriced) this.notice.set(`Se actualizó el costo de ${repriced} concepto${repriced === 1 ? '' : 's'} con este proveedor.`);
    if (this.id) return;
    const supplier = this.suppliers().find((s) => s.id === supplierId);
    if (!supplier) return;
    this.form.controls.currency.setValue(supplier.currency);
    if (supplier.lead_time_days !== null) {
      this.form.controls.expected_date.setValue(addDays(this.form.controls.issue_date.value, supplier.lead_time_days));
    }
  }

  private load(id: string): void {
    this.service.get(id).subscribe({
      next: (order) => {
        if (order.status !== 'draft') {
          void this.router.navigate(['/panel/ordenes-compra', order.id]);
          return;
        }
        this.loadingOrder = true;
        this.items.clear();
        order.items.forEach((x) => {
          const row = this.item({ ...x });
          applyQuantityRule(row.controls.quantity, x.allows_fractions);
          this.items.push(row);
        });
        this.form.patchValue({
          supplier_id: order.supplier_id,
          quote_id: order.quote_id ?? '',
          issue_date: order.issue_date,
          expected_date: order.expected_date ?? '',
          currency: order.currency,
          notes: order.notes ?? '',
        });
        this.loadingOrder = false;
        this.loading.set(false);
      },
      error: () => this.fail(),
    });
  }

  private has(code: (typeof PERMISSIONS)[keyof typeof PERMISSIONS]): boolean {
    return Boolean(this.user?.permissions?.includes(code));
  }

  private fail(): void {
    this.error.set('No fue posible cargar la información necesaria.');
    this.loading.set(false);
  }
}
