import { DataTransfer } from '../../shared/ui/data-transfer/data-transfer';
import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import {
  DELIVERY_STATUS_LABELS,
  DeliveryStatus,
  DeliverySummary,
  downloadCsv,
  PendingQuote,
} from '../../core/models/operations.models';
import { localToday } from '../../core/models/payment.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { DeliveryService } from '../../core/services/operations.service';
import { SessionService } from '../../core/services/session.service';

type Tab = 'open' | 'delivered' | 'cancelled' | 'all';

/** Entregas a clientes y cotizaciones aceptadas que faltan por programar. */
@Component({
  selector: 'app-delivery-list-page',
  imports: [RouterLink, DataTransfer],
  templateUrl: './delivery-list-page.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss'],
})
export class DeliveryListPage {
  private readonly service = inject(DeliveryService);
  private readonly user = inject(SessionService).getUser();

  readonly canCreate = Boolean(this.user?.permissions?.includes(PERMISSIONS.deliveriesCreate));
  readonly statusLabels = DELIVERY_STATUS_LABELS;
  readonly today = localToday();

  readonly tab = signal<Tab>('open');
  readonly loading = signal(true);
  readonly error = signal('');
  readonly deliveries = signal<DeliverySummary[]>([]);
  readonly pending = signal<PendingQuote[]>([]);
  readonly search = signal('');

  readonly counts = computed(() => {
    const all = this.deliveries();
    return {
      open: all.filter((d) => d.status === 'scheduled' || d.status === 'in_transit').length,
      late: all.filter((d) => (d.status === 'scheduled' || d.status === 'in_transit') && d.scheduled_date < this.today).length,
      today: all.filter((d) => (d.status === 'scheduled' || d.status === 'in_transit') && d.scheduled_date === this.today).length,
      delivered: all.filter((d) => d.status === 'delivered').length,
      cancelled: all.filter((d) => d.status === 'cancelled').length,
    };
  });

  readonly visible = computed(() => {
    const tab = this.tab();
    const term = this.search().trim().toLocaleLowerCase('es');
    const statuses: Record<Tab, DeliveryStatus[]> = {
      open: ['scheduled', 'in_transit'],
      delivered: ['delivered'],
      cancelled: ['cancelled'],
      all: ['scheduled', 'in_transit', 'delivered', 'cancelled'],
    };
    const rows = this.deliveries().filter(
      (d) =>
        statuses[tab].includes(d.status) &&
        (!term || `${d.folio} ${d.client_name} ${d.quote_folio} ${d.owner_name}`.toLocaleLowerCase('es').includes(term)),
    );
    // Las abiertas, de la más próxima a la más lejana; el resto, de la más reciente.
    return tab === 'open' ? [...rows].sort((a, b) => a.scheduled_date.localeCompare(b.scheduled_date)) : rows;
  });

  constructor() {
    this.service.list().subscribe({
      next: (rows) => {
        this.deliveries.set(rows);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible consultar las entregas.');
      },
    });
    this.service.pendingQuotes().subscribe({ next: (rows) => this.pending.set(rows) });
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  isLate(d: DeliverySummary): boolean {
    return (d.status === 'scheduled' || d.status === 'in_transit') && d.scheduled_date < this.today;
  }

  pendingItems(quote: PendingQuote): number {
    return quote.items.filter((i) => Number(i.pending) > 0).length;
  }

  export(): void {
    downloadCsv(
      `entregas-${this.today}.csv`,
      this.visible().map((d) => ({
        folio: d.folio,
        cotizacion: d.quote_folio,
        cliente: d.client_name,
        responsable: d.owner_name,
        programada: d.scheduled_date,
        estado: DELIVERY_STATUS_LABELS[d.status],
        entregada: d.delivered_at ?? '',
        recibio: d.received_by ?? '',
        evidencias: d.evidences_count,
      })),
    );
  }
}
