import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, inject, signal } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { Client } from '../../core/models/client.models';
import { Contact } from '../../core/models/contact.models';
import {
  Contract,
  TICKET_CATEGORY_LABELS,
  TICKET_PRIORITY_LABELS,
  TicketCategory,
  TicketPriority,
} from '../../core/models/crm-service.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { ClientService } from '../../core/services/client.service';
import { ContactService } from '../../core/services/contact.service';
import { ContractService, TicketService, UserOption, UserOptionsService } from '../../core/services/crm-service.service';
import { SessionService } from '../../core/services/session.service';
import { Combobox, ComboOption } from '../../shared/ui/combobox/combobox';
import { QuickClientDialog } from '../../shared/ui/quick-client-dialog/quick-client-dialog';

/** Alta y edición de tickets: cliente, contrato y contacto, prioridad y responsable. */
@Component({
  selector: 'app-ticket-form-page',
  imports: [RouterLink, Combobox, QuickClientDialog],
  templateUrl: './ticket-form-page.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss', './tickets.scss'],
})
export class TicketFormPage {
  private readonly service = inject(TicketService);
  private readonly contactService = inject(ContactService);
  private readonly contractService = inject(ContractService);
  private readonly router = inject(Router);
  private readonly route = inject(ActivatedRoute);
  private readonly permissions = inject(SessionService).getUser()?.permissions ?? [];
  readonly ticketId = this.route.snapshot.paramMap.get('ticketId');

  readonly canCreateClient = this.permissions.includes(PERMISSIONS.clientsCreate);
  readonly canViewContracts = this.permissions.includes(PERMISSIONS.contractsView);
  readonly categories = Object.entries(TICKET_CATEGORY_LABELS) as [TicketCategory, string][];
  readonly priorities = Object.entries(TICKET_PRIORITY_LABELS) as [TicketPriority, string][];

  readonly loading = signal(true);
  readonly busy = signal(false);
  readonly error = signal('');
  readonly clients = signal<Client[]>([]);
  readonly contacts = signal<Contact[]>([]);
  readonly contracts = signal<Contract[]>([]);
  readonly users = signal<UserOption[]>([]);
  readonly quickClient = signal(false);

  readonly clientId = signal<string | null>(null);
  readonly contractId = signal<string | null>(null);
  readonly contactId = signal<string | null>(null);
  readonly title = signal('');
  readonly description = signal('');
  readonly category = signal<TicketCategory>('support');
  readonly priority = signal<TicketPriority>('normal');
  readonly assigneeId = signal<string | null>(null);
  readonly dueDate = signal('');

  readonly clientOptions = computed<ComboOption[]>(() => this.clients().map((c) => ({ value: c.id, label: c.company_name, hint: c.email })));
  readonly contactOptions = computed<ComboOption[]>(() => this.contacts().map((c) => ({ value: c.id, label: c.full_name, hint: c.email ?? c.phone ?? '' })));
  readonly contractOptions = computed<ComboOption[]>(() =>
    this.contracts()
      .filter((c) => c.status === 'active' || c.id === this.contractId())
      .map((c) => ({ value: c.id, label: `${c.folio} · ${c.title}`, hint: `Vence ${c.end_date}` })),
  );
  readonly userOptions = computed<ComboOption[]>(() => [{ value: '', label: 'Sin asignar' }, ...this.users().map((u) => ({ value: u.id, label: u.name }))]);

  constructor() {
    inject(UserOptionsService).options().subscribe({ next: (u) => this.users.set(u), error: () => undefined });
    inject(ClientService).list().subscribe({
      next: (clients) => {
        this.clients.set(clients.filter((c) => c.status === 'active'));
        if (this.ticketId) {
          this.service.get(this.ticketId).subscribe({
            next: (t) => {
              this.selectClient(t.client_id, false);
              this.contractId.set(t.contract_id);
              this.contactId.set(t.contact_id);
              this.title.set(t.title);
              this.description.set(t.description ?? '');
              this.category.set(t.category);
              this.priority.set(t.priority);
              this.assigneeId.set(t.assignee_user_id);
              this.dueDate.set(t.due_date ?? '');
              this.loading.set(false);
            },
            error: () => {
              this.loading.set(false);
              this.error.set('No fue posible cargar el ticket.');
            },
          });
          return;
        }
        const query = this.route.snapshot.queryParamMap;
        if (query.get('cliente')) this.selectClient(query.get('cliente')!, true, query.get('contrato'));
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible consultar los clientes.');
      },
    });
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  /** Al cambiar de cliente se cargan sus contactos y contratos. */
  selectClient(id: string, reset = true, contractId: string | null = null): void {
    this.clientId.set(id || null);
    if (reset) {
      this.contactId.set(null);
      this.contractId.set(contractId);
    }
    this.contacts.set([]);
    this.contracts.set([]);
    if (!id) return;
    this.contactService.list(id).subscribe({
      next: (rows) => {
        this.contacts.set(rows);
        if (reset && !this.contactId()) this.contactId.set(rows.find((c) => c.is_primary)?.id ?? null);
      },
      error: () => undefined,
    });
    if (this.canViewContracts) {
      this.contractService.list({ clientId: id }).subscribe({ next: (rows) => this.contracts.set(rows), error: () => undefined });
    }
  }

  clientCreated(client: Client): void {
    this.clients.update((rows) => [...rows, client].sort((a, b) => a.company_name.localeCompare(b.company_name, 'es')));
    this.quickClient.set(false);
    this.selectClient(client.id);
  }

  save(): void {
    if (!this.clientId()) return this.error.set('Elige el cliente.');
    if (this.title().trim().length < 3) return this.error.set('Describe el problema en el título (mínimo 3 caracteres).');
    this.busy.set(true);
    this.error.set('');
    this.service
      .save(
        {
          client_id: this.clientId()!, contract_id: this.contractId(), contact_id: this.contactId(),
          title: this.title().trim(), description: this.description().trim() || null, category: this.category(),
          priority: this.priority(), assignee_user_id: this.assigneeId() || null, due_date: this.dueDate() || null,
        },
        this.ticketId ?? undefined,
      )
      .subscribe({
        next: (t) => void this.router.navigate(['/panel/tickets', t.id]),
        error: (e: HttpErrorResponse) => {
          this.busy.set(false);
          this.error.set(e.error?.detail?.message ?? 'No fue posible guardar el ticket.');
        },
      });
  }
}
