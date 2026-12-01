import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { PERMISSIONS } from '../../core/models/permission.models';
import { formatQuantity, PendingQuote, PendingQuoteItem } from '../../core/models/operations.models';
import { localToday } from '../../core/models/payment.models';
import { DeliveryService } from '../../core/services/operations.service';
import { SessionService } from '../../core/services/session.service';
import { Combobox, ComboOption } from '../../shared/ui/combobox/combobox';

interface Line {
  item: PendingQuoteItem;
  include: boolean;
  quantity: number;
}

/** Programar la entrega (total o parcial) de una cotización aceptada. */
@Component({
  selector: 'app-delivery-form-page',
  imports: [RouterLink, Combobox],
  templateUrl: './delivery-form-page.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss', './delivery-form-page.scss'],
})
export class DeliveryFormPage {
  private readonly service = inject(DeliveryService);
  private readonly router = inject(Router);
  private readonly currentUser = inject(SessionService).getUser();
  readonly qty = formatQuantity;
  readonly canCreatePurchaseOrders = Boolean(
    this.currentUser?.permissions?.includes(PERMISSIONS.purchaseOrdersCreate),
  );

  readonly loading = signal(true);
  readonly error = signal('');
  readonly busy = signal(false);
  readonly quotes = signal<PendingQuote[]>([]);
  readonly assignees = signal<{ id: string; name: string }[]>([]);
  readonly quoteId = signal<string | null>(null);
  readonly lines = signal<Line[]>([]);

  readonly scheduledDate = signal(localToday());
  readonly ownerId = signal<string | null>(this.currentUser?.id ?? null);
  readonly address = signal('');
  readonly contactName = signal('');
  readonly contactPhone = signal('');
  readonly notes = signal('');

  readonly quoteOptions = computed<ComboOption[]>(() =>
    this.quotes().map((q) => ({ value: q.quote_id, label: `${q.quote_folio} · ${q.client_name}`, hint: q.owner_name })),
  );
  readonly ownerOptions = computed<ComboOption[]>(() => this.assignees().map((u) => ({ value: u.id, label: u.name })));
  readonly quote = computed(() => this.quotes().find((q) => q.quote_id === this.quoteId()) ?? null);

  /** Lo que falta en existencia para surtir todo lo pendiente de la cotización. */
  readonly shortages = computed(() =>
    this.lines()
      .filter((l) => l.item.tracks_stock && l.item.product_id)
      .map((l) => ({ line: l, missing: Number(l.item.pending) - this.available(l.item) }))
      .filter((s) => s.missing > 0),
  );

  constructor() {
    const requested = inject(ActivatedRoute).snapshot.queryParamMap.get('cotizacion');
    this.service.assignees().subscribe({ next: (rows) => this.assignees.set(rows) });
    this.service.pendingQuotes().subscribe({
      next: (rows) => {
        this.quotes.set(rows);
        this.loading.set(false);
        if (requested && rows.some((q) => q.quote_id === requested)) this.selectQuote(requested);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible consultar las cotizaciones por entregar.');
      },
    });
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  selectQuote(quoteId: string): void {
    this.quoteId.set(quoteId || null);
    const quote = this.quote();
    this.lines.set(
      (quote?.items ?? [])
        .filter((item) => Number(item.pending) > 0)
        .map((item) => {
          // De cajón se entrega solo lo que hay en existencia; lo demás queda pendiente.
          const quantity = Math.min(Number(item.pending), this.available(item));
          return { item, include: quantity > 0, quantity };
        }),
    );
    if (quote) {
      this.contactName.set(quote.client_contact ?? '');
      this.contactPhone.set(quote.client_phone ?? '');
      this.ownerId.set(this.ownerId() ?? quote.owner_user_id);
    }
  }

  /** Existencia que se puede entregar (en unidades completas si no admite fracciones). */
  available(item: PendingQuoteItem): number {
    if (!item.tracks_stock) return Number(item.pending);
    const stock = Math.max(Number(item.stock_available ?? 0), 0);
    return item.allows_fractions ? stock : Math.floor(stock);
  }

  /** Abre una orden de compra precargada con lo que falta para esta cotización. */
  orderShortages(): void {
    const quote = this.quote();
    if (!quote) return;
    const faltantes = this.shortages()
      .map((s) => `${s.line.item.quote_item_id}:${s.line.item.allows_fractions ? +s.missing.toFixed(2) : Math.ceil(s.missing)}`)
      .join(',');
    void this.router.navigate(['/panel/ordenes-compra/nueva'], {
      queryParams: { cotizacion: quote.quote_id, faltantes },
    });
  }

  toggle(index: number): void {
    this.lines.update((lines) => lines.map((l, i) => (i === index ? { ...l, include: !l.include } : l)));
  }

  setQuantity(index: number, event: Event): void {
    const quantity = Number((event.target as HTMLInputElement).value);
    this.lines.update((lines) => lines.map((l, i) => (i === index ? { ...l, quantity } : l)));
  }

  save(): void {
    const quote = this.quote();
    const chosen = this.lines().filter((l) => l.include);
    if (!quote) return this.error.set('Elige la cotización a entregar.');
    if (!chosen.length) return this.error.set('Marca al menos una partida.');
    for (const line of chosen) {
      if (!(line.quantity > 0)) return this.error.set(`Indica la cantidad de «${line.item.description}».`);
      if (line.item.tracks_stock && line.quantity > this.available(line.item)) {
        return this.error.set(
          `De «${line.item.description}» solo hay ${this.qty(this.available(line.item))} en existencia; entrega lo disponible y genera una orden de compra por lo que falta.`,
        );
      }
      if (line.quantity > Number(line.item.pending)) {
        return this.error.set(`De «${line.item.description}» solo quedan ${this.qty(line.item.pending)} por entregar.`);
      }
      if (!line.item.allows_fractions && !Number.isInteger(line.quantity)) {
        return this.error.set(`«${line.item.description}» se entrega en unidades completas.`);
      }
    }
    if (!this.scheduledDate()) return this.error.set('Indica la fecha de entrega.');
    this.busy.set(true);
    this.error.set('');
    this.service
      .create({
        quote_id: quote.quote_id,
        scheduled_date: this.scheduledDate(),
        owner_user_id: this.ownerId(),
        address: this.address().trim() || null,
        contact_name: this.contactName().trim() || null,
        contact_phone: this.contactPhone().trim() || null,
        notes: this.notes().trim() || null,
        items: chosen.map((l) => ({ quote_item_id: l.item.quote_item_id, quantity: l.quantity })),
      })
      .subscribe({
        next: (delivery) => void this.router.navigate(['/panel/entregas', delivery.id]),
        error: (e: HttpErrorResponse) => {
          this.busy.set(false);
          const detail = e.error?.detail;
          this.error.set(
            detail?.code === 'EXCEEDS_PENDING'
              ? `De «${detail.item}» solo quedan ${this.qty(detail.pending)} por entregar.`
              : detail?.message ?? 'No fue posible programar la entrega.',
          );
        },
      });
  }
}
