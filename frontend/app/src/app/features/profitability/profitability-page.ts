import { DataTransfer } from '../../shared/ui/data-transfer/data-transfer';
import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { formatMoney } from '../../core/models/currency.models';
import {
  COMMISSION_STATUS_LABELS,
  CommissionBasis,
  CommissionPayment,
  CommissionSettings,
  CurrencyTotals,
  downloadCsv,
  OperationSummary,
} from '../../core/models/operations.models';
import { localToday } from '../../core/models/payment.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { ProfitabilityService } from '../../core/services/operations.service';
import { SessionService } from '../../core/services/session.service';
import { ComboOption } from '../../shared/ui/combobox/combobox';
import { MultiSelect } from '../../shared/ui/multi-select/multi-select';

type Tab = 'operations' | 'commissions' | 'settings';

/** Utilidad por operación y comisiones de vendedores. */
@Component({
  selector: 'app-profitability-page',
  imports: [RouterLink, MultiSelect, DataTransfer],
  templateUrl: './profitability-page.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss', './profitability-page.scss'],
})
export class ProfitabilityPage {
  private readonly service = inject(ProfitabilityService);
  private readonly user = inject(SessionService).getUser();

  readonly canManageCommissions = Boolean(this.user?.permissions?.includes(PERMISSIONS.commissionsManage));
  readonly commissionLabels = COMMISSION_STATUS_LABELS;

  readonly tab = signal<Tab>('operations');
  readonly loading = signal(true);
  readonly error = signal('');
  readonly notice = signal('');
  readonly from = signal(`${localToday().slice(0, 4)}-01-01`);
  readonly to = signal(localToday());
  readonly sellers = signal<string[]>([]);
  readonly commissionFilter = signal<string[]>([]);
  readonly operations = signal<OperationSummary[]>([]);
  readonly totals = signal<CurrencyTotals[]>([]);
  readonly payments = signal<CommissionPayment[]>([]);
  readonly paymentsLoaded = signal(false);
  readonly settings = signal<CommissionSettings | null>(null);
  readonly rate = signal<number>(10);
  readonly basis = signal<CommissionBasis>('profit');
  /** Operaciones con partidas sin costo sin confirmar: se suman con aviso o no se suman. */
  readonly missingCostPolicy = signal<'warn' | 'exclude'>('warn');
  /** Operaciones con partidas sin costo que nadie ha confirmado. */
  readonly pendingReview = computed(() => this.visible().filter((o) => o.needs_cost_review));
  readonly userRates = signal<Partial<Record<string, string>>>({});
  readonly saving = signal(false);

  readonly sellerOptions = computed<ComboOption[]>(() => {
    const map = new Map(this.operations().map((o) => [o.owner_user_id, o.owner_name]));
    return [...map].map(([value, label]) => ({ value, label })).sort((a, b) => a.label.localeCompare(b.label, 'es'));
  });
  readonly commissionOptions: ComboOption[] = Object.entries(COMMISSION_STATUS_LABELS).map(([value, label]) => ({ value, label }));

  readonly visible = computed(() => {
    const sellers = this.sellers();
    const statuses = this.commissionFilter();
    return this.operations().filter(
      (o) => (!sellers.length || sellers.includes(o.owner_user_id)) && (!statuses.length || statuses.includes(o.commission_status)),
    );
  });

  /** Totales de lo que está a la vista (respeta los filtros de vendedor y comisión). */
  readonly visibleTotals = computed(() => {
    const filtered = this.sellers().length || this.commissionFilter().length;
    if (!filtered) return this.totals();
    const map = new Map<string, CurrencyTotals>();
    for (const o of this.visible()) {
      const t = map.get(o.currency) ?? {
        currency: o.currency, revenue: 0, purchase_cost: 0, expenses: 0, profit: 0, margin: null,
        commission_pending: 0, commission_paid: 0, commission_awaiting: 0, collected: 0, collected_net: 0,
        receivable: 0, realized_profit: 0, operations: 0, pending_review: 0, excluded: 0,
      };
      if (o.needs_cost_review) {
        t.pending_review += 1;
        if (this.missingCostPolicy() === 'exclude') {
          t.excluded += 1;
          map.set(o.currency, t);
          continue;
        }
      }
      t.revenue = Number(t.revenue) + Number(o.revenue);
      t.purchase_cost = Number(t.purchase_cost) + Number(o.purchase_cost);
      t.expenses = Number(t.expenses) + Number(o.expenses);
      t.profit = Number(t.profit) + Number(o.profit);
      t.collected = Number(t.collected) + Number(o.collected);
      t.collected_net = Number(t.collected_net) + Number(o.collected_net);
      t.receivable = Number(t.receivable) + Number(o.balance);
      t.realized_profit = Number(t.realized_profit) + Number(o.realized_profit);
      if (o.commission_status === 'paid') t.commission_paid = Number(t.commission_paid) + Number(o.commission_amount);
      else if (o.commission_status === 'awaiting_collection') t.commission_awaiting = Number(t.commission_awaiting) + Number(o.commission_amount);
      else t.commission_pending = Number(t.commission_pending) + Number(o.commission_amount);
      t.operations += 1;
      t.margin = Number(t.revenue) > 0 ? ((Number(t.profit) / Number(t.revenue)) * 100).toFixed(1) : null;
      map.set(o.currency, t);
    }
    return [...map.values()];
  });

  constructor() {
    this.load();
  }

  load(): void {
    this.loading.set(true);
    this.service.list({ from: this.from(), to: this.to() }).subscribe({
      next: (data) => {
        this.operations.set(data.operations);
        this.totals.set(data.totals);
        this.missingCostPolicy.set(data.missing_cost_policy ?? 'warn');
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible calcular la utilidad.');
      },
    });
  }

  showTab(tab: Tab): void {
    this.tab.set(tab);
    if (tab === 'commissions' && !this.paymentsLoaded()) this.loadPayments();
    if (tab === 'settings' && !this.settings()) {
      this.service.settings().subscribe({
        next: (s) => this.applySettings(s),
        error: () => this.error.set('No fue posible consultar la configuración de comisiones.'),
      });
    }
  }

  private loadPayments(): void {
    this.service.commissionPayments().subscribe({
      next: (rows) => {
        this.payments.set(rows);
        this.paymentsLoaded.set(true);
      },
      error: () => this.error.set('No fue posible consultar las comisiones liquidadas.'),
    });
  }

  private applySettings(s: CommissionSettings): void {
    this.settings.set(s);
    this.rate.set(Number(s.commission_rate));
    this.basis.set(s.commission_basis);
    this.missingCostPolicy.set(s.missing_cost_policy ?? 'warn');
    this.userRates.set(Object.fromEntries(s.users.map((u) => [u.user_id, u.commission_rate === null ? '' : String(Number(u.commission_rate))])));
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  money(value: number | string, currency: string): string {
    return formatMoney(value, currency);
  }

  setUserRate(userId: string, value: string): void {
    this.userRates.update((rates) => ({ ...rates, [userId]: value }));
  }

  saveSettings(): void {
    const rate = Number(this.rate());
    if (!(rate >= 0 && rate <= 100)) return this.error.set('El porcentaje debe estar entre 0 y 100.');
    const users = Object.entries(this.userRates()).map(([user_id, value]) => ({
      user_id,
      commission_rate: value === '' || value === undefined ? null : Number(value),
    }));
    if (users.some((u) => u.commission_rate !== null && !(u.commission_rate >= 0 && u.commission_rate <= 100))) {
      return this.error.set('Los porcentajes por vendedor deben estar entre 0 y 100.');
    }
    this.saving.set(true);
    this.error.set('');
    this.service
      .saveSettings({ commission_rate: rate, commission_basis: this.basis(), missing_cost_policy: this.missingCostPolicy(), users })
      .subscribe({
      next: (s) => {
        this.saving.set(false);
        this.applySettings(s);
        this.notice.set('Configuración guardada. Las comisiones por liquidar se recalculan con los nuevos porcentajes; las ya liquidadas no cambian.');
        this.load();
      },
      error: () => {
        this.saving.set(false);
        this.error.set('No fue posible guardar la configuración.');
      },
    });
  }

  export(): void {
    downloadCsv(
      `utilidad-${this.from()}-a-${this.to()}.csv`,
      this.visible().map((o) => ({
        operacion: o.quote_folio,
        fecha: o.issue_date,
        cliente: o.client_name,
        vendedor: o.owner_name,
        moneda: o.currency,
        venta: o.revenue,
        costo: o.purchase_cost,
        gastos: o.expenses,
        utilidad: o.profit,
        cobrado_con_iva: o.collected,
        saldo_por_cobrar: o.balance,
        utilidad_realizada: o.realized_profit,
        margen: o.margin ?? '',
        comision: o.commission_amount,
        estado_comision: COMMISSION_STATUS_LABELS[o.commission_status],
        costo_incompleto: o.has_missing_cost ? 'sí' : 'no',
      })),
    );
  }
}
