import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { ActivatedRoute, RouterLink } from '@angular/router';

import { formatMoney } from '../../core/models/currency.models';
import {
  CostLine,
  COMMISSION_STATUS_LABELS,
  COST_SOURCE_LABELS,
  EXPENSE_CATEGORY_LABELS,
  ExpenseCategory,
  formatQuantity,
  OperationDetail,
  OperationExpense,
} from '../../core/models/operations.models';
import { localToday } from '../../core/models/payment.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { ProfitabilityService } from '../../core/services/operations.service';
import { SessionService } from '../../core/services/session.service';

type Dialog = 'expense' | 'pay' | 'void' | null;

/** Utilidad de una operación: venta, costo por partida, gastos y comisión. */
@Component({
  selector: 'app-operation-detail-page',
  imports: [RouterLink],
  templateUrl: './operation-detail-page.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss', './profitability-page.scss'],
})
export class OperationDetailPage {
  private readonly service = inject(ProfitabilityService);
  private readonly user = inject(SessionService).getUser();
  private readonly quoteId = inject(ActivatedRoute).snapshot.paramMap.get('quoteId') ?? '';

  readonly canExpenses = Boolean(this.user?.permissions?.includes(PERMISSIONS.expensesManage));
  readonly canCommissions = Boolean(this.user?.permissions?.includes(PERMISSIONS.commissionsManage));
  readonly sourceLabels = COST_SOURCE_LABELS;
  readonly categoryLabels = EXPENSE_CATEGORY_LABELS;
  readonly categories = Object.entries(EXPENSE_CATEGORY_LABELS) as [ExpenseCategory, string][];
  readonly commissionLabels = COMMISSION_STATUS_LABELS;
  readonly qty = formatQuantity;

  readonly op = signal<OperationDetail | null>(null);
  readonly loading = signal(true);
  readonly error = signal('');
  readonly busy = signal(false);
  readonly dialog = signal<Dialog>(null);
  readonly formError = signal('');

  readonly expenseDate = signal(localToday());
  readonly expenseCategory = signal<ExpenseCategory>('freight');
  readonly expenseDescription = signal('');
  readonly expenseAmount = signal<number | null>(null);
  readonly expenseReference = signal('');
  readonly payDate = signal(localToday());
  readonly payReference = signal('');
  readonly payNotes = signal('');
  readonly voidReason = signal('');

  /** Revisión de utilidad: partidas sin costo (o con costo capturado) y su costo unitario. */
  readonly reviewLines = computed(() =>
    (this.op()?.lines ?? []).filter(
      (l) => l.quote_item_id && (l.cost_override !== null || +l.missing_quantity > 0 || l.source === 'missing'),
    ),
  );
  readonly reviewCosts = signal<Partial<Record<string, string>>>({});
  readonly reviewError = signal('');

  constructor() {
    this.service.get(this.quoteId).subscribe({
      next: (op) => {
        this.setOp(op);
        this.loading.set(false);
      },
      error: (e: HttpErrorResponse) => {
        this.loading.set(false);
        this.error.set(e.status === 409 ? 'Solo las cotizaciones aceptadas tienen utilidad.' : 'No fue posible calcular la operación.');
      },
    });
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  money(value: number | string | null | undefined): string {
    return formatMoney(value ?? 0, this.op()?.currency);
  }

  open(dialog: Dialog): void {
    this.formError.set('');
    if (dialog === 'expense') {
      this.expenseDate.set(localToday());
      this.expenseCategory.set('freight');
      this.expenseDescription.set('');
      this.expenseAmount.set(null);
      this.expenseReference.set('');
    }
    if (dialog === 'pay') {
      this.payDate.set(localToday());
      this.payReference.set('');
      this.payNotes.set('');
    }
    if (dialog === 'void') this.voidReason.set('');
    this.dialog.set(dialog);
  }

  private done(op: OperationDetail): void {
    this.busy.set(false);
    this.dialog.set(null);
    this.setOp(op);
  }

  private setOp(op: OperationDetail): void {
    this.op.set(op);
    const costs: Record<string, string> = {};
    for (const line of op.lines) {
      if (line.quote_item_id && line.cost_override !== null) costs[line.quote_item_id] = String(+line.cost_override);
    }
    this.reviewCosts.set(costs);
  }

  setReviewCost(line: CostLine, event: Event): void {
    const value = this.value(event);
    this.reviewCosts.update((costs) => ({ ...costs, [line.quote_item_id!]: value }));
  }

  /** Guarda los costos capturados y, si se pide, confirma (o des-confirma) la utilidad. */
  saveReview(confirmed: boolean | null): void {
    const costs: { quote_item_id: string; unit_cost: number | null }[] = [];
    for (const line of this.reviewLines()) {
      const raw = (this.reviewCosts()[line.quote_item_id!] ?? '').trim();
      if (raw !== '' && !(Number(raw) >= 0)) {
        return this.reviewError.set(`El costo de «${line.description}» debe ser un número mayor o igual a 0.`);
      }
      costs.push({ quote_item_id: line.quote_item_id!, unit_cost: raw === '' ? null : Number(raw) });
    }
    this.reviewError.set('');
    this.busy.set(true);
    this.service.reviewCosts(this.quoteId, { costs, confirmed }).subscribe({
      next: (op) => this.done(op),
      error: (e: HttpErrorResponse) => {
        this.busy.set(false);
        this.reviewError.set(e.error?.detail?.message ?? 'No fue posible guardar la revisión.');
      },
    });
  }

  dateTime(value: string): string {
    return new Date(value).toLocaleString('es-MX', { dateStyle: 'medium', timeStyle: 'short' });
  }

  private failed(e: HttpErrorResponse, fallback: string): void {
    this.busy.set(false);
    this.formError.set(e.error?.detail?.message ?? fallback);
  }

  saveExpense(): void {
    const amount = Number(this.expenseAmount());
    if (this.expenseDescription().trim().length < 2) return this.formError.set('Describe el gasto.');
    if (!(amount > 0)) return this.formError.set('Indica un monto mayor que 0.');
    this.busy.set(true);
    this.service
      .addExpense(this.quoteId, {
        expense_date: this.expenseDate(),
        category: this.expenseCategory(),
        description: this.expenseDescription().trim(),
        amount,
        reference: this.expenseReference().trim() || null,
      })
      .subscribe({
        next: (op) => this.done(op),
        error: (e: HttpErrorResponse) => this.failed(e, 'No fue posible registrar el gasto.'),
      });
  }

  removeExpense(expense: OperationExpense): void {
    if (!confirm(`¿Eliminar el gasto "${expense.description}"?`)) return;
    this.service.deleteExpense(this.quoteId, expense.id).subscribe({
      next: () =>
        this.service.get(this.quoteId).subscribe({ next: (op) => this.setOp(op) }),
      error: () => this.error.set('No fue posible eliminar el gasto.'),
    });
  }

  payCommission(): void {
    this.busy.set(true);
    this.service
      .payCommission(this.quoteId, {
        paid_date: this.payDate(),
        reference: this.payReference().trim() || null,
        notes: this.payNotes().trim() || null,
      })
      .subscribe({
        next: (op) => this.done(op),
        error: (e: HttpErrorResponse) => this.failed(e, 'No fue posible liquidar la comisión.'),
      });
  }

  voidCommission(): void {
    const payment = this.op()?.commission_payment;
    const reason = this.voidReason().trim();
    if (!payment) return;
    if (reason.length < 3) return this.formError.set('Escribe el motivo.');
    this.busy.set(true);
    this.service.voidCommission(this.quoteId, payment.id, reason).subscribe({
      next: (op) => this.done(op),
      error: (e: HttpErrorResponse) => this.failed(e, 'No fue posible anular la comisión.'),
    });
  }
}
