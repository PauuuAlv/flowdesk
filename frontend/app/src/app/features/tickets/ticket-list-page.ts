import { DataTransfer } from '../../shared/ui/data-transfer/data-transfer';
import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import {
  Ticket,
  TICKET_CATEGORY_LABELS,
  TICKET_PRIORITY_LABELS,
  TICKET_STATUS_LABELS,
  TicketStatus,
} from '../../core/models/crm-service.models';
import { downloadCsv } from '../../core/models/operations.models';
import { localToday } from '../../core/models/payment.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { TicketService } from '../../core/services/crm-service.service';
import { SessionService } from '../../core/services/session.service';
import { ComboOption } from '../../shared/ui/combobox/combobox';
import { MultiSelect } from '../../shared/ui/multi-select/multi-select';

type Tab = 'open' | 'mine' | 'resolved' | 'all';

/** Tickets de soporte: abiertos, asignados a mí y resueltos. */
@Component({
  selector: 'app-ticket-list-page',
  imports: [RouterLink, MultiSelect, DataTransfer],
  templateUrl: './ticket-list-page.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss', './tickets.scss'],
})
export class TicketListPage {
  private readonly service = inject(TicketService);
  private readonly session = inject(SessionService).getUser();

  readonly canCreate = Boolean(this.session?.permissions?.includes(PERMISSIONS.ticketsCreate));
  readonly statusLabels = TICKET_STATUS_LABELS;
  readonly priorityLabels = TICKET_PRIORITY_LABELS;
  readonly categoryLabels = TICKET_CATEGORY_LABELS;
  readonly priorityOptions: ComboOption[] = Object.entries(TICKET_PRIORITY_LABELS).map(([value, label]) => ({ value, label }));

  readonly loading = signal(true);
  readonly error = signal('');
  readonly tickets = signal<Ticket[]>([]);
  readonly tab = signal<Tab>('open');
  readonly search = signal('');
  readonly priorities = signal<string[]>([]);

  readonly counts = computed(() => {
    const all = this.tickets();
    const open = all.filter((t) => t.status === 'open' || t.status === 'in_progress');
    return {
      open: open.length,
      urgent: open.filter((t) => t.priority === 'urgent' || t.priority === 'high').length,
      overdue: open.filter((t) => t.is_overdue).length,
      mine: open.filter((t) => t.assignee_user_id === this.session?.id).length,
      unassigned: open.filter((t) => !t.assignee_user_id).length,
    };
  });

  readonly visible = computed(() => {
    const tab = this.tab();
    const term = this.search().trim().toLocaleLowerCase('es');
    const priorities = this.priorities();
    const order = { urgent: 0, high: 1, normal: 2, low: 3 };
    const statuses: Record<Tab, TicketStatus[]> = {
      open: ['open', 'in_progress'],
      mine: ['open', 'in_progress'],
      resolved: ['resolved', 'closed'],
      all: ['open', 'in_progress', 'resolved', 'closed'],
    };
    const rows = this.tickets().filter(
      (t) =>
        statuses[tab].includes(t.status) &&
        (tab !== 'mine' || t.assignee_user_id === this.session?.id) &&
        (!priorities.length || priorities.includes(t.priority)) &&
        (!term || `${t.folio} ${t.title} ${t.client_name}`.toLocaleLowerCase('es').includes(term)),
    );
    return tab === 'open' || tab === 'mine'
      ? [...rows].sort((a, b) => order[a.priority] - order[b.priority] || a.created_at.localeCompare(b.created_at))
      : rows;
  });

  constructor() {
    this.load();
  }

  load(): void {
    this.service.list().subscribe({
      next: (rows) => {
        this.tickets.set(rows);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible consultar los tickets.');
      },
    });
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  age(ticket: Ticket): string {
    const days = Math.floor((Date.now() - new Date(ticket.created_at).getTime()) / 86_400_000);
    return days === 0 ? 'hoy' : days === 1 ? 'hace 1 día' : `hace ${days} días`;
  }

  export(): void {
    downloadCsv(
      `tickets-${localToday()}.csv`,
      this.visible().map((t) => ({
        folio: t.folio, titulo: t.title, cliente: t.client_name, contrato: t.contract_folio ?? '',
        categoria: TICKET_CATEGORY_LABELS[t.category], prioridad: TICKET_PRIORITY_LABELS[t.priority],
        estado: TICKET_STATUS_LABELS[t.status], responsable: t.assignee_name ?? '', creado: t.created_at.slice(0, 10),
        fecha_limite: t.due_date ?? '', resuelto: t.resolved_at?.slice(0, 10) ?? '',
      })),
    );
  }
}
