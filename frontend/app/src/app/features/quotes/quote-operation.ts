import { Component, computed, inject, input, OnInit, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { formatMoney } from '../../core/models/currency.models';
import {
  DELIVERY_STATUS_LABELS,
  DeliverySummary,
  formatQuantity,
  OperationDetail,
  PendingQuote,
} from '../../core/models/operations.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { DeliveryService, ProfitabilityService } from '../../core/services/operations.service';
import { ContractService } from '../../core/services/crm-service.service';
import { Contract, CONTRACT_STATUS_LABELS } from '../../core/models/crm-service.models';
import { SessionService } from '../../core/services/session.service';
import { QuoteCollections } from './quote-collections';

/**
 * En una cotización aceptada: avance de las entregas al cliente y resumen de
 * su utilidad (cada parte solo si el usuario tiene permiso).
 */
@Component({
  selector: 'app-quote-operation',
  imports: [RouterLink, QuoteCollections],
  templateUrl: './quote-operation.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss', './quote-operation.scss'],
})
export class QuoteOperation implements OnInit {
  private readonly deliveries = inject(DeliveryService);
  private readonly profitability = inject(ProfitabilityService);
  private readonly permissions = inject(SessionService).getUser()?.permissions ?? [];

  readonly quoteId = input.required<string>();

  readonly canViewDeliveries = this.permissions.includes(PERMISSIONS.deliveriesView);
  readonly canCreateDeliveries = this.permissions.includes(PERMISSIONS.deliveriesCreate);
  readonly canViewProfit = this.permissions.includes(PERMISSIONS.profitabilityView);
  readonly canViewContracts = this.permissions.includes(PERMISSIONS.contractsView);
  readonly canCreateContract = this.permissions.includes(PERMISSIONS.contractsCreate);
  readonly contractLabels = CONTRACT_STATUS_LABELS;
  readonly contracts = signal<Contract[]>([]);
  private readonly contractService = inject(ContractService);
  readonly statusLabels = DELIVERY_STATUS_LABELS;
  readonly qty = formatQuantity;

  readonly progress = signal<PendingQuote | null>(null);
  readonly list = signal<DeliverySummary[]>([]);
  readonly operation = signal<OperationDetail | null>(null);

  readonly hasPending = computed(() => (this.progress()?.items ?? []).some((i) => Number(i.pending) > 0));

  ngOnInit(): void {
    if (this.canViewDeliveries) {
      this.deliveries.quoteStatus(this.quoteId()).subscribe({ next: (p) => this.progress.set(p) });
      this.deliveries.list({ quoteId: this.quoteId() }).subscribe({ next: (rows) => this.list.set(rows) });
    }
    if (this.canViewContracts) {
      this.contractService.list({ quoteId: this.quoteId() }).subscribe({ next: (rows) => this.contracts.set(rows), error: () => undefined });
    }
    if (this.canViewProfit) {
      this.profitability.get(this.quoteId()).subscribe({ next: (op) => this.operation.set(op) });
    }
  }

  money(value: number | string): string {
    return formatMoney(value, this.operation()?.currency);
  }
}
