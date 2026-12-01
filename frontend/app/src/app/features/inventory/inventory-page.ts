import { DataTransfer } from '../../shared/ui/data-transfer/data-transfer';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';

import { CURRENCY_OPTIONS, formatMoney } from '../../core/models/currency.models';
import {
  downloadCsv,
  formatQuantity,
  InventoryMovement,
  MOVEMENT_SOURCE_LABELS,
  MOVEMENT_TYPE_LABELS,
  MovementSource,
  MovementType,
  StockItem,
  StockResponse,
} from '../../core/models/operations.models';
import { localToday } from '../../core/models/payment.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { InventoryService } from '../../core/services/operations.service';
import { SessionService } from '../../core/services/session.service';
import { Combobox, ComboOption } from '../../shared/ui/combobox/combobox';
import { MultiSelect } from '../../shared/ui/multi-select/multi-select';

type Tab = 'stock' | 'movements';

/** Inventario: existencias por producto, kárdex y movimientos manuales. */
@Component({
  selector: 'app-inventory-page',
  imports: [RouterLink, Combobox, MultiSelect, DataTransfer],
  templateUrl: './inventory-page.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss', './inventory-page.scss'],
})
export class InventoryPage {
  private readonly service = inject(InventoryService);
  private readonly user = inject(SessionService).getUser();

  readonly canAdjust = Boolean(this.user?.permissions?.includes(PERMISSIONS.inventoryAdjust));
  readonly typeLabels = MOVEMENT_TYPE_LABELS;
  readonly sourceLabels = MOVEMENT_SOURCE_LABELS;
  readonly currencyOptions = CURRENCY_OPTIONS;
  readonly qty = formatQuantity;

  readonly tab = signal<Tab>('stock');
  readonly loading = signal(true);
  readonly error = signal('');
  readonly notice = signal('');
  readonly data = signal<StockResponse | null>(null);
  readonly movements = signal<InventoryMovement[]>([]);
  readonly movementsLoading = signal(false);

  // Filtros de existencias.
  readonly search = signal('');
  readonly categories = signal<string[]>([]);
  readonly onlyLow = signal(false);
  readonly highlighted = signal<string | null>(null);

  // Filtros del kárdex.
  readonly movementProduct = signal<string | null>(null);
  readonly movementTypes = signal<string[]>([]);
  readonly movementSources = signal<string[]>([]);
  readonly movementFrom = signal('');
  readonly movementTo = signal('');

  readonly typeOptions: ComboOption[] = Object.entries(MOVEMENT_TYPE_LABELS).map(([value, label]) => ({ value, label }));
  readonly sourceOptions: ComboOption[] = Object.entries(MOVEMENT_SOURCE_LABELS).map(([value, label]) => ({ value, label }));

  readonly items = computed(() => this.data()?.items ?? []);
  readonly categoryOptions = computed<ComboOption[]>(() =>
    [...new Set(this.items().map((i) => i.category ?? 'Sin categoría'))]
      .sort((a, b) => a.localeCompare(b, 'es'))
      .map((c) => ({ value: c, label: c })),
  );
  readonly productOptions = computed<ComboOption[]>(() =>
    this.items().map((i) => ({ value: i.product_id, label: i.name, hint: `${i.sku} · ${this.qty(i.stock_quantity)} ${i.unit_name ?? ''}` })),
  );
  readonly visibleItems = computed(() => {
    const term = this.search().trim().toLocaleLowerCase('es');
    const categories = this.categories();
    return this.items().filter(
      (i) =>
        (!term || `${i.name} ${i.sku} ${i.brand ?? ''}`.toLocaleLowerCase('es').includes(term)) &&
        (!categories.length || categories.includes(i.category ?? 'Sin categoría')) &&
        (!this.onlyLow() || i.is_low || Number(i.stock_quantity) <= 0),
    );
  });
  readonly visibleMovements = computed(() => {
    const types = this.movementTypes();
    const sources = this.movementSources();
    return this.movements().filter(
      (m) => (!types.length || types.includes(m.movement_type)) && (!sources.length || sources.includes(m.source)),
    );
  });

  // Diálogo de movimiento.
  readonly dialogOpen = signal(false);
  readonly formProduct = signal<string | null>(null);
  readonly formType = signal<MovementType>('in');
  readonly formQuantity = signal<number | null>(null);
  readonly formCost = signal<number | null>(null);
  readonly formCurrency = signal('MXN');
  readonly formDate = signal(localToday());
  readonly formReference = signal('');
  readonly formNotes = signal('');
  readonly formError = signal('');
  readonly busy = signal(false);
  readonly formItem = computed(() => this.items().find((i) => i.product_id === this.formProduct()) ?? null);
  readonly formResult = computed(() => {
    const item = this.formItem();
    const quantity = Number(this.formQuantity() ?? 0);
    if (!item) return null;
    const current = Number(item.stock_quantity);
    if (this.formType() === 'adjustment') return quantity;
    return this.formType() === 'in' ? current + quantity : current - quantity;
  });

  // Diálogo de existencia mínima.
  readonly minItem = signal<StockItem | null>(null);
  readonly minValue = signal<number | null>(null);

  constructor() {
    const productId = inject(ActivatedRoute).snapshot.queryParamMap.get('producto');
    this.highlighted.set(productId);
    this.load();
  }

  load(): void {
    this.service.stock().subscribe({
      next: (data) => {
        this.data.set(data);
        this.loading.set(false);
        const highlighted = data.items.find((i) => i.product_id === this.highlighted());
        if (highlighted) this.search.set(highlighted.name);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible consultar el inventario.');
      },
    });
  }

  showTab(tab: Tab): void {
    this.tab.set(tab);
    if (tab === 'movements') this.loadMovements();
  }

  showKardex(item: StockItem): void {
    this.movementProduct.set(item.product_id);
    this.showTab('movements');
  }

  loadMovements(): void {
    this.movementsLoading.set(true);
    this.service
      .movements({
        productId: this.movementProduct() ?? undefined,
        from: this.movementFrom() || undefined,
        to: this.movementTo() || undefined,
      })
      .subscribe({
        next: (rows) => {
          this.movements.set(rows);
          this.movementsLoading.set(false);
        },
        error: () => {
          this.movementsLoading.set(false);
          this.error.set('No fue posible consultar los movimientos.');
        },
      });
  }

  setMovementProduct(value: string): void {
    this.movementProduct.set(value || null);
    this.loadMovements();
  }

  clearMovementProduct(): void {
    this.movementProduct.set(null);
    this.loadMovements();
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  numberValue(event: Event): number | null {
    const raw = (event.target as HTMLInputElement).value;
    return raw === '' ? null : Number(raw);
  }

  money(value: number | string | null, currency: string | null): string {
    return value === null ? '—' : formatMoney(value, currency);
  }

  stockClass(item: StockItem): string {
    if (Number(item.stock_quantity) <= 0) return 'bad';
    return item.is_low ? 'warn' : '';
  }

  openMovement(item?: StockItem, type: MovementType = 'in'): void {
    this.formProduct.set(item?.product_id ?? null);
    this.formType.set(type);
    this.formQuantity.set(type === 'adjustment' && item ? Number(item.stock_quantity) : null);
    this.formCost.set(item?.average_cost != null ? Number(item.average_cost) : null);
    this.formCurrency.set(item?.cost_currency ?? 'MXN');
    this.formDate.set(localToday());
    this.formReference.set('');
    this.formNotes.set('');
    this.formError.set('');
    this.dialogOpen.set(true);
  }

  setFormType(type: MovementType): void {
    this.formType.set(type);
    const item = this.formItem();
    if (type === 'adjustment' && item) this.formQuantity.set(Number(item.stock_quantity));
  }

  selectFormProduct(productId: string): void {
    this.formProduct.set(productId || null);
    const item = this.formItem();
    if (item) {
      this.formCost.set(item.average_cost != null ? Number(item.average_cost) : null);
      this.formCurrency.set(item.cost_currency ?? 'MXN');
      if (this.formType() === 'adjustment') this.formQuantity.set(Number(item.stock_quantity));
    }
  }

  saveMovement(): void {
    const item = this.formItem();
    const quantity = this.formQuantity();
    const type = this.formType();
    if (!item) return this.formError.set('Elige el producto.');
    if (quantity === null || quantity < 0 || (type !== 'adjustment' && quantity === 0)) {
      return this.formError.set(type === 'adjustment' ? 'Indica la existencia contada.' : 'Indica una cantidad mayor que 0.');
    }
    if (!item.allows_fractions && !Number.isInteger(quantity)) {
      return this.formError.set(`«${item.name}» se maneja por ${item.unit_name?.toLowerCase() ?? 'unidad'} completa: usa un número entero.`);
    }
    if (type !== 'in' && !this.formNotes().trim()) {
      return this.formError.set(type === 'out' ? 'Escribe el motivo de la salida.' : 'Escribe el motivo del ajuste.');
    }
    if (type === 'out' && quantity > Number(item.stock_quantity)) {
      return this.formError.set(`Solo hay ${this.qty(item.stock_quantity)} en existencia.`);
    }
    this.busy.set(true);
    this.formError.set('');
    this.service
      .createMovement({
        product_id: item.product_id,
        movement_type: type,
        quantity,
        unit_cost: type === 'in' ? this.formCost() : null,
        currency: type === 'in' && this.formCost() !== null ? this.formCurrency() : null,
        movement_date: this.formDate(),
        reference: this.formReference().trim() || null,
        notes: this.formNotes().trim() || null,
      })
      .subscribe({
        next: (movement) => {
          this.busy.set(false);
          this.dialogOpen.set(false);
          this.notice.set(
            `${MOVEMENT_TYPE_LABELS[movement.movement_type]} registrada: «${movement.product_name}» queda con ${this.qty(movement.balance_after)}.`,
          );
          this.load();
          if (this.tab() === 'movements') this.loadMovements();
        },
        error: (e: HttpErrorResponse) => {
          this.busy.set(false);
          const detail = e.error?.detail;
          this.formError.set(
            detail?.code === 'INSUFFICIENT_STOCK'
              ? `Solo hay ${this.qty(detail.available)} en existencia.`
              : detail?.code === 'NO_DIFFERENCE'
                ? 'La existencia contada es igual a la registrada; no hay nada que ajustar.'
                : detail?.message ?? 'No fue posible registrar el movimiento.',
          );
        },
      });
  }

  openMinStock(item: StockItem): void {
    this.minItem.set(item);
    this.minValue.set(Number(item.min_stock));
    this.formError.set('');
  }

  saveMinStock(): void {
    const item = this.minItem();
    const value = this.minValue();
    if (!item || value === null || value < 0) return this.formError.set('Indica una cantidad de 0 o más.');
    if (!item.allows_fractions && !Number.isInteger(value)) return this.formError.set('Usa un número entero.');
    this.busy.set(true);
    this.service.setMinStock(item.product_id, value).subscribe({
      next: (updated) => {
        this.busy.set(false);
        this.minItem.set(null);
        this.data.update((data) =>
          data ? { ...data, items: data.items.map((i) => (i.product_id === updated.product_id ? updated : i)), low_count: data.items.filter((i) => (i.product_id === updated.product_id ? updated : i).is_low).length } : data,
        );
      },
      error: () => {
        this.busy.set(false);
        this.formError.set('No fue posible guardar la existencia mínima.');
      },
    });
  }

  exportStock(): void {
    downloadCsv(
      `inventario-${localToday()}.csv`,
      this.visibleItems().map((i) => ({
        sku: i.sku,
        producto: i.name,
        categoria: i.category ?? '',
        marca: i.brand ?? '',
        unidad: i.unit_name ?? i.unit,
        existencia: i.stock_quantity,
        minimo: i.min_stock,
        costo_promedio: i.average_cost ?? '',
        moneda: i.cost_currency ?? '',
        valor: i.stock_value,
        ultimo_movimiento: i.last_movement_date ?? '',
      })),
    );
  }

  exportMovements(): void {
    downloadCsv(
      `kardex-${localToday()}.csv`,
      this.visibleMovements().map((m) => ({
        fecha: m.movement_date,
        sku: m.product_sku,
        producto: m.product_name,
        tipo: MOVEMENT_TYPE_LABELS[m.movement_type],
        origen: MOVEMENT_SOURCE_LABELS[m.source],
        cantidad: m.quantity,
        saldo: m.balance_after,
        costo_unitario: m.unit_cost ?? '',
        moneda: m.currency ?? '',
        referencia: m.reference ?? '',
        usuario: m.user_name ?? '',
        notas: m.notes ?? '',
      })),
    );
  }

  sourceLabel(source: MovementSource): string {
    return MOVEMENT_SOURCE_LABELS[source] ?? source;
  }
}
