import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { Client } from '../../core/models/client.models';
import { BILLING_LABELS, BillingFrequency } from '../../core/models/crm-service.models';
import { CURRENCY_OPTIONS } from '../../core/models/currency.models';
import { localToday } from '../../core/models/payment.models';
import { Quote } from '../../core/models/quote.models';
import { ClientService } from '../../core/services/client.service';
import { ContractService, UserOption, UserOptionsService } from '../../core/services/crm-service.service';
import { QuoteService } from '../../core/services/quote.service';
import { SessionService } from '../../core/services/session.service';
import { Combobox, ComboOption } from '../../shared/ui/combobox/combobox';

function addYear(date: string): string {
  const [y, m, d] = date.split('-').map(Number);
  const end = new Date(y + 1, m - 1, d - 1);
  return `${end.getFullYear()}-${String(end.getMonth() + 1).padStart(2, '0')}-${String(end.getDate()).padStart(2, '0')}`;
}

/** Alta y edición de contratos; desde una cotización aceptada se prellenan los datos. */
@Component({
  selector: 'app-contract-form-page',
  imports: [RouterLink, Combobox],
  templateUrl: './contract-form-page.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss', './contracts.scss'],
})
export class ContractFormPage {
  private readonly service = inject(ContractService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);
  private readonly session = inject(SessionService).getUser();
  readonly contractId = this.route.snapshot.paramMap.get('contractId');

  readonly billing = Object.entries(BILLING_LABELS) as [BillingFrequency, string][];
  readonly currencyOptions = CURRENCY_OPTIONS;
  readonly loading = signal(true);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly clients = signal<Client[]>([]);
  readonly quotes = signal<Quote[]>([]);
  readonly users = signal<UserOption[]>([]);

  readonly clientId = signal<string | null>(null);
  readonly quoteId = signal<string | null>(null);
  readonly ownerId = signal<string | null>(this.session?.id ?? null);
  readonly title = signal('');
  readonly startDate = signal(localToday());
  readonly endDate = signal(addYear(localToday()));
  readonly amount = signal<number>(0);
  readonly currency = signal(this.session?.tenant_currency ?? 'MXN');
  readonly frequency = signal<BillingFrequency>('annual');
  readonly noticeDays = signal(30);
  readonly autoRenew = signal(false);
  readonly terms = signal('');

  readonly clientOptions = computed<ComboOption[]>(() => this.clients().map((c) => ({ value: c.id, label: c.company_name, hint: c.email })));
  readonly quoteOptions = computed<ComboOption[]>(() =>
    this.quotes()
      .filter((q) => q.status === 'accepted' && (!this.clientId() || q.client_id === this.clientId()))
      .map((q) => ({ value: q.id, label: q.folio, hint: `${q.client_name} · ${q.total} ${q.currency}` })),
  );
  readonly ownerOptions = computed<ComboOption[]>(() => this.users().map((u) => ({ value: u.id, label: u.name })));

  constructor() {
    let pending = 3;
    const done = () => {
      pending -= 1;
      if (pending === 0) this.afterLoad();
    };
    inject(ClientService).list().subscribe({ next: (c) => this.clients.set(c), error: () => undefined, complete: done });
    inject(QuoteService).list().subscribe({ next: (q) => this.quotes.set(q), error: () => done(), complete: done });
    inject(UserOptionsService).options().subscribe({ next: (u) => this.users.set(u), error: () => done(), complete: done });
  }

  private afterLoad(): void {
    if (this.contractId) {
      this.service.get(this.contractId).subscribe({
        next: (c) => {
          this.clientId.set(c.client_id);
          this.quoteId.set(c.quote_id);
          this.ownerId.set(c.owner_user_id);
          this.title.set(c.title);
          this.startDate.set(c.start_date);
          this.endDate.set(c.end_date);
          this.amount.set(Number(c.amount));
          this.currency.set(c.currency);
          this.frequency.set(c.billing_frequency);
          this.noticeDays.set(c.renewal_notice_days);
          this.autoRenew.set(c.auto_renew);
          this.terms.set(c.terms ?? '');
          this.loading.set(false);
        },
        error: () => {
          this.loading.set(false);
          this.error.set('No fue posible cargar el contrato.');
        },
      });
      return;
    }
    const fromQuote = this.route.snapshot.queryParamMap.get('cotizacion');
    if (fromQuote) this.selectQuote(fromQuote);
    this.loading.set(false);
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  selectClient(id: string): void {
    this.clientId.set(id || null);
    const quote = this.quotes().find((q) => q.id === this.quoteId());
    if (quote && quote.client_id !== id) this.quoteId.set(null);
  }

  /** Al elegir la cotización se prellenan cliente, monto, moneda, título y responsable. */
  selectQuote(id: string): void {
    this.quoteId.set(id || null);
    const quote = this.quotes().find((q) => q.id === id);
    if (!quote) return;
    this.clientId.set(quote.client_id);
    this.amount.set(Number(quote.subtotal) - Number(quote.discount ?? 0));
    this.currency.set(quote.currency);
    this.ownerId.set(quote.owner_user_id);
    if (!this.title()) this.title.set(`${quote.opportunity_name ?? 'Contrato'} · ${quote.folio}`);
  }

  setStart(value: string): void {
    this.startDate.set(value);
    if (value && (!this.endDate() || this.endDate() < value)) this.endDate.set(addYear(value));
  }

  save(): void {
    if (!this.clientId()) return this.error.set('Elige el cliente.');
    if (this.title().trim().length < 2) return this.error.set('Escribe el título del contrato.');
    if (!this.startDate() || !this.endDate()) return this.error.set('Indica las fechas de inicio y fin.');
    if (this.endDate() < this.startDate()) return this.error.set('La fecha de fin no puede ser anterior al inicio.');
    if (!(this.amount() >= 0)) return this.error.set('El monto no puede ser negativo.');
    this.busy.set(true);
    this.error.set('');
    this.service
      .save(
        {
          client_id: this.clientId()!, quote_id: this.quoteId(), owner_user_id: this.ownerId(),
          title: this.title().trim(), start_date: this.startDate(), end_date: this.endDate(), amount: this.amount(),
          currency: this.currency(), billing_frequency: this.frequency(), renewal_notice_days: this.noticeDays(),
          auto_renew: this.autoRenew(), terms: this.terms().trim() || null,
        },
        this.contractId ?? undefined,
      )
      .subscribe({
        next: (c) => void this.router.navigate(['/panel/contratos', c.id]),
        error: (e: HttpErrorResponse) => {
          this.busy.set(false);
          this.error.set(e.error?.detail?.message ?? 'No fue posible guardar el contrato.');
        },
      });
  }
}
