import { HttpErrorResponse } from '@angular/common/http';
import { Component, inject, signal } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { BILLING_LABELS, Contract, CONTRACT_STATUS_LABELS, Ticket, TICKET_STATUS_LABELS } from '../../core/models/crm-service.models';
import { formatMoney } from '../../core/models/currency.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { ContractService, TicketService } from '../../core/services/crm-service.service';
import { SessionService } from '../../core/services/session.service';
import { DocumentsPanel } from '../../shared/ui/documents-panel/documents-panel';

type Dialog = 'cancel' | 'start' | 'complete' | 'decline' | null;

function shiftYear(date: string, years: number, minusDay = false): string {
  const [y, m, d] = date.split('-').map(Number);
  const result = new Date(y + years, m - 1, d - (minusDay ? 1 : 0));
  return `${result.getFullYear()}-${String(result.getMonth() + 1).padStart(2, '0')}-${String(result.getDate()).padStart(2, '0')}`;
}

/** Detalle del contrato: vigencia, renovación, tickets ligados y documentos. */
@Component({
  selector: 'app-contract-detail-page',
  imports: [RouterLink, DocumentsPanel],
  templateUrl: './contract-detail-page.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss', './contracts.scss'],
})
export class ContractDetailPage {
  private readonly service = inject(ContractService);
  private readonly ticketService = inject(TicketService);
  private readonly router = inject(Router);
  private readonly id = inject(ActivatedRoute).snapshot.paramMap.get('contractId') ?? '';
  private readonly permissions = inject(SessionService).getUser()?.permissions ?? [];

  readonly canUpdate = this.permissions.includes(PERMISSIONS.contractsUpdate);
  readonly canTickets = this.permissions.includes(PERMISSIONS.ticketsView);
  readonly canCreateTicket = this.permissions.includes(PERMISSIONS.ticketsCreate);
  readonly statusLabels = CONTRACT_STATUS_LABELS;
  readonly billingLabels = BILLING_LABELS;
  readonly ticketLabels = TICKET_STATUS_LABELS;

  readonly contract = signal<Contract | null>(null);
  readonly tickets = signal<Ticket[]>([]);
  readonly loading = signal(true);
  readonly error = signal('');
  readonly dialog = signal<Dialog>(null);
  readonly busy = signal(false);
  readonly formError = signal('');
  readonly reason = signal('');
  readonly notes = signal('');
  readonly newStart = signal('');
  readonly newEnd = signal('');
  readonly newAmount = signal(0);

  constructor() {
    this.load();
  }

  load(): void {
    this.service.get(this.id).subscribe({
      next: (c) => {
        this.contract.set(c);
        this.loading.set(false);
        if (this.canTickets) {
          this.ticketService.list({ clientId: c.client_id }).subscribe({
            next: (rows) => this.tickets.set(rows.filter((t) => t.contract_id === c.id)),
            error: () => undefined,
          });
        }
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible cargar el contrato.');
      },
    });
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  money(value: number | string): string {
    return formatMoney(value, this.contract()?.currency);
  }

  open(dialog: Dialog): void {
    const c = this.contract();
    this.formError.set('');
    this.reason.set('');
    this.notes.set('');
    if (dialog === 'complete' && c) {
      const [y, m, d] = c.end_date.split('-').map(Number);
      const next = new Date(y, m - 1, d + 1);
      const nextStart = `${next.getFullYear()}-${String(next.getMonth() + 1).padStart(2, '0')}-${String(next.getDate()).padStart(2, '0')}`;
      this.newStart.set(nextStart);
      this.newEnd.set(shiftYear(nextStart, 1, true));
      this.newAmount.set(Number(c.amount));
    }
    this.dialog.set(dialog);
  }

  private fail(e: HttpErrorResponse, fallback: string): void {
    this.busy.set(false);
    this.formError.set(e.error?.detail?.message ?? fallback);
  }

  confirmCancel(): void {
    if (this.reason().trim().length < 3) return this.formError.set('Escribe el motivo de la cancelación.');
    this.busy.set(true);
    this.service.cancel(this.id, this.reason().trim()).subscribe({
      next: (c) => {
        this.busy.set(false);
        this.dialog.set(null);
        this.contract.set(c);
      },
      error: (e: HttpErrorResponse) => this.fail(e, 'No fue posible cancelar el contrato.'),
    });
  }

  confirmStart(): void {
    this.busy.set(true);
    this.service.startRenewal(this.id, this.notes().trim() || null).subscribe({
      next: () => {
        this.busy.set(false);
        this.dialog.set(null);
        this.load();
      },
      error: (e: HttpErrorResponse) => this.fail(e, 'No fue posible iniciar la renovación.'),
    });
  }

  confirmComplete(): void {
    const renewalId = this.contract()?.open_renewal_id;
    if (!renewalId) return;
    if (!this.newStart() || !this.newEnd() || this.newEnd() < this.newStart()) return this.formError.set('Revisa las fechas del nuevo periodo.');
    this.busy.set(true);
    this.service
      .completeRenewal(this.id, renewalId, {
        start_date: this.newStart(), end_date: this.newEnd(), amount: this.newAmount(), notes: this.notes().trim() || null,
      })
      .subscribe({
        next: (created) => {
          this.busy.set(false);
          this.dialog.set(null);
          void this.router.navigate(['/panel/contratos', created.id]);
        },
        error: (e: HttpErrorResponse) => this.fail(e, 'No fue posible completar la renovación.'),
      });
  }

  confirmDecline(): void {
    const renewalId = this.contract()?.open_renewal_id;
    if (!renewalId) return;
    if (this.reason().trim().length < 3) return this.formError.set('Escribe por qué no se renovará.');
    this.busy.set(true);
    this.service.cancelRenewal(this.id, renewalId, this.reason().trim()).subscribe({
      next: () => {
        this.busy.set(false);
        this.dialog.set(null);
        this.load();
      },
      error: (e: HttpErrorResponse) => this.fail(e, 'No fue posible cerrar la renovación.'),
    });
  }

  daysLabel(days: number): string {
    if (days < 0) return `venció hace ${-days} días`;
    if (days === 0) return 'vence hoy';
    return `faltan ${days} días`;
  }
}
