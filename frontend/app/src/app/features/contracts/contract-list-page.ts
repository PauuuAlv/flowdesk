import { DataTransfer } from '../../shared/ui/data-transfer/data-transfer';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import {
  BILLING_LABELS,
  Contract,
  CONTRACT_STATUS_LABELS,
  ContractEffectiveStatus,
  Renewal,
  RENEWAL_STATUS_LABELS,
} from '../../core/models/crm-service.models';
import { formatMoney } from '../../core/models/currency.models';
import { downloadCsv } from '../../core/models/operations.models';
import { localToday } from '../../core/models/payment.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { ContractService } from '../../core/services/crm-service.service';
import { SessionService } from '../../core/services/session.service';

type Tab = 'contracts' | 'renewals';

/** Contratos vigentes, por renovar y su historial de renovaciones. */
@Component({
  selector: 'app-contract-list-page',
  imports: [RouterLink, DataTransfer],
  templateUrl: './contract-list-page.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss', './contracts.scss'],
})
export class ContractListPage {
  private readonly service = inject(ContractService);
  private readonly permissions = inject(SessionService).getUser()?.permissions ?? [];

  readonly canCreate = this.permissions.includes(PERMISSIONS.contractsCreate);
  readonly canUpdate = this.permissions.includes(PERMISSIONS.contractsUpdate);
  readonly statusLabels = CONTRACT_STATUS_LABELS;
  readonly renewalLabels = RENEWAL_STATUS_LABELS;
  readonly billingLabels = BILLING_LABELS;

  readonly tab = signal<Tab>('contracts');
  readonly loading = signal(true);
  readonly error = signal('');
  readonly notice = signal('');
  readonly contracts = signal<Contract[]>([]);
  readonly renewals = signal<Renewal[]>([]);
  readonly search = signal('');
  readonly statusFilter = signal<ContractEffectiveStatus | 'all' | 'current'>('current');
  readonly busy = signal(false);

  readonly counts = computed(() => {
    const all = this.contracts();
    const count = (s: ContractEffectiveStatus) => all.filter((c) => c.effective_status === s).length;
    return { active: count('active'), expiring: count('expiring'), expired: count('expired') };
  });
  readonly visible = computed(() => {
    const term = this.search().trim().toLocaleLowerCase('es');
    const status = this.statusFilter();
    return this.contracts().filter(
      (c) =>
        (status === 'all' ||
          (status === 'current' ? ['active', 'expiring', 'expired'].includes(c.effective_status) : c.effective_status === status)) &&
        (!term || `${c.folio} ${c.title} ${c.client_name}`.toLocaleLowerCase('es').includes(term)),
    );
  });
  readonly pendingRenewals = computed(() => this.renewals().filter((r) => r.status === 'pending' || r.status === 'in_progress').length);

  constructor() {
    this.load();
  }

  load(): void {
    this.service.list().subscribe({
      next: (rows) => {
        this.contracts.set(rows);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible consultar los contratos.');
      },
    });
    this.service.renewals().subscribe({ next: (rows) => this.renewals.set(rows), error: () => undefined });
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  money(value: number | string, currency: string): string {
    return formatMoney(value, currency);
  }

  daysLabel(days: number): string {
    if (days < 0) return `Venció hace ${-days} ${days === -1 ? 'día' : 'días'}`;
    if (days === 0) return 'Vence hoy';
    return `Vence en ${days} ${days === 1 ? 'día' : 'días'}`;
  }

  startRenewal(renewal: Renewal): void {
    this.busy.set(true);
    this.service.startRenewal(renewal.contract_id, null).subscribe({
      next: () => {
        this.busy.set(false);
        this.notice.set(`Renovación de ${renewal.contract_folio} en proceso. Complétala desde el contrato.`);
        this.load();
      },
      error: (e: HttpErrorResponse) => {
        this.busy.set(false);
        this.error.set(e.error?.detail?.message ?? 'No fue posible iniciar la renovación.');
      },
    });
  }

  export(): void {
    downloadCsv(
      `contratos-${localToday()}.csv`,
      this.visible().map((c) => ({
        folio: c.folio, titulo: c.title, cliente: c.client_name, cotizacion: c.quote_folio ?? '', responsable: c.owner_name,
        inicio: c.start_date, fin: c.end_date, monto: c.amount, moneda: c.currency, facturacion: BILLING_LABELS[c.billing_frequency],
        estado: CONTRACT_STATUS_LABELS[c.effective_status],
      })),
    );
  }
}
