import { Component, inject, input, OnInit, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import {
  ClientHistory,
  CONTRACT_STATUS_LABELS,
  TICKET_PRIORITY_LABELS,
  TICKET_STATUS_LABELS,
} from '../../core/models/crm-service.models';
import { formatMoney } from '../../core/models/currency.models';
import { DocumentService } from '../../core/services/crm-service.service';

const QUOTE_LABELS: Record<string, string> = {
  draft: 'Borrador', sent: 'Enviada', accepted: 'Aceptada', rejected: 'Rechazada', expired: 'Vencida',
};
const ACTIVITY_LABELS: Record<string, string> = { pending: 'Pendiente', completed: 'Completada', cancelled: 'Cancelada' };

/** RF-016: historial resumido del cliente (oportunidades, cotizaciones, contratos, tickets y actividades). */
@Component({
  selector: 'app-client-history',
  imports: [RouterLink],
  template: `
    @if (history(); as h) {
      <section class="card">
        <header>
          <div>
            <h2>Historial del cliente</h2>
            <p>{{ h.contacts }} {{ h.contacts === 1 ? 'contacto' : 'contactos' }} · lo más reciente de cada módulo.</p>
          </div>
        </header>
        <div class="history-grid">
          @if (h.opportunities) {
            <div>
              <h3>Oportunidades ({{ h.opportunities.length }})</h3>
              @for (o of h.opportunities; track o.id) {
                <a class="row" routerLink="/panel/oportunidades" [queryParams]="{ oportunidad: o.id }">
                  <span>{{ o.name }}</span><small>{{ money(o.amount, o.currency) }} · {{ o.closed ? 'Cerrada' : 'Abierta' }}</small>
                </a>
              } @empty {
                <p class="hint">Sin oportunidades.</p>
              }
            </div>
          }
          @if (h.quotes) {
            <div>
              <h3>Cotizaciones ({{ h.quotes.length }})</h3>
              @for (q of h.quotes; track q.id) {
                <a class="row" [routerLink]="['/panel/cotizaciones', q.id]">
                  <span>{{ q.folio }}</span><small>{{ money(q.total, q.currency) }} · {{ quoteLabel(q.status) }}</small>
                </a>
              } @empty {
                <p class="hint">Sin cotizaciones.</p>
              }
            </div>
          }
          @if (h.contracts) {
            <div>
              <h3>Contratos ({{ h.contracts.length }})</h3>
              @for (c of h.contracts; track c.id) {
                <a class="row" [routerLink]="['/panel/contratos', c.id]">
                  <span>{{ c.folio }} · {{ c.title }}</span><small>Vence {{ c.end_date }} · {{ contractLabels[c.status] }}</small>
                </a>
              } @empty {
                <p class="hint">Sin contratos.</p>
              }
            </div>
          }
          @if (h.tickets) {
            <div>
              <h3>Tickets ({{ h.tickets.length }})</h3>
              @for (t of h.tickets; track t.id) {
                <a class="row" [routerLink]="['/panel/tickets', t.id]">
                  <span>{{ t.folio }} · {{ t.title }}</span><small>{{ ticketLabels[t.status] }} · prioridad {{ priorityLabels[t.priority].toLowerCase() }}</small>
                </a>
              } @empty {
                <p class="hint">Sin tickets.</p>
              }
            </div>
          }
          @if (h.activities) {
            <div>
              <h3>Actividades ({{ h.activities.length }})</h3>
              @for (a of h.activities; track a.id) {
                <a class="row" routerLink="/panel/actividades" [queryParams]="{ actividad: a.id }">
                  <span>{{ a.title }}</span><small>{{ a.date.slice(0, 10) }} · {{ activityLabel(a.status) }}</small>
                </a>
              } @empty {
                <p class="hint">Sin actividades.</p>
              }
            </div>
          }
        </div>
      </section>
    }
  `,
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss'],
  styles: `
    :host { display: block; margin-top: 1.25rem; }
    .history-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(15rem, 1fr)); gap: 1rem 1.5rem; }
    h3 { margin: 0 0 0.5rem; color: var(--flowdesk-navy); font-size: 0.9rem; }
    .row { display: grid; gap: 0.1rem; padding: 0.45rem 0; border-top: 1px solid var(--flowdesk-border); color: var(--flowdesk-navy); text-decoration: none; }
    .row:hover span { text-decoration: underline; }
    .row span { font-weight: 650; overflow-wrap: anywhere; }
    .row small { color: var(--flowdesk-muted); font-size: 0.78rem; }
  `,
})
export class ClientHistoryPanel implements OnInit {
  private readonly service = inject(DocumentService);
  readonly clientId = input.required<string>();
  readonly history = signal<ClientHistory | null>(null);
  readonly contractLabels = CONTRACT_STATUS_LABELS;
  readonly ticketLabels = TICKET_STATUS_LABELS;
  readonly priorityLabels = TICKET_PRIORITY_LABELS;

  ngOnInit(): void {
    this.service.clientHistory(this.clientId()).subscribe({ next: (h) => this.history.set(h) });
  }

  money(value: string, currency: string): string {
    return formatMoney(value, currency);
  }

  quoteLabel(status: string): string {
    return QUOTE_LABELS[status] ?? status;
  }

  activityLabel(status: string): string {
    return ACTIVITY_LABELS[status] ?? status;
  }
}
