import { DataTransfer } from '../../shared/ui/data-transfer/data-transfer';
import { HttpErrorResponse } from '@angular/common/http';
import { Component, computed, DestroyRef, inject, signal } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';

import { Activity, ActivityStatus, ActivityType } from '../../core/models/activity.models';
import { Client } from '../../core/models/client.models';
import {
  Lead,
  LEAD_SOURCE_LABELS,
  LEAD_STATUS_LABELS,
  LeadPipeline,
  LeadSource,
  LeadStage,
} from '../../core/models/crm-service.models';
import { CURRENCY_OPTIONS, formatMoney } from '../../core/models/currency.models';
import { downloadCsv } from '../../core/models/operations.models';
import { localToday } from '../../core/models/payment.models';
import { PERMISSIONS } from '../../core/models/permission.models';
import { ActivityService } from '../../core/services/activity.service';
import { ClientService } from '../../core/services/client.service';
import { LeadService, UserOption, UserOptionsService } from '../../core/services/crm-service.service';
import { SessionService } from '../../core/services/session.service';
import { Combobox, ComboOption } from '../../shared/ui/combobox/combobox';

type Tab = 'open' | 'converted' | 'discarded' | 'all';
type Dialog = 'form' | 'discard' | 'convert' | null;
type View = 'pipeline' | 'list';

/** Ayuda bajo el nombre de cada columna según su tipo. */
const STAGE_HINTS: Record<LeadStage['stage_type'], string> = {
  normal: 'En seguimiento',
  won: 'Se convirtió en cliente',
  lost: 'No se concretó (con motivo)',
};

interface ActivityDraft {
  activity_type: ActivityType;
  title: string;
  scheduled_at: string;
  owner_user_id: string;
  description: string;
}

interface LeadForm {
  full_name: string;
  company_name: string;
  email: string;
  phone: string;
  job_title: string;
  source: LeadSource;
  owner_user_id: string;
  estimated_amount: string;
  currency: string;
  notes: string;
}

/** Prospectos (EPIC-007): registro, seguimiento por estado y conversión. */
@Component({
  selector: 'app-lead-list-page',
  imports: [RouterLink, Combobox, DataTransfer],
  templateUrl: './lead-list-page.html',
  styleUrls: ['../../shared/ui/module-page.scss', '../../shared/ui/module-data.scss', './lead-list-page.scss', './lead-pipeline.scss'],
})
export class LeadListPage {
  private readonly service = inject(LeadService);
  private readonly activityService = inject(ActivityService);
  private readonly route = inject(ActivatedRoute);
  private readonly clients = inject(ClientService);
  private readonly router = inject(Router);
  private readonly session = inject(SessionService).getUser();
  private readonly permissions = this.session?.permissions ?? [];

  readonly canCreate = this.permissions.includes(PERMISSIONS.leadsCreate);
  readonly canUpdate = this.permissions.includes(PERMISSIONS.leadsUpdate);
  readonly canConvert = this.permissions.includes(PERMISSIONS.leadsConvert);
  readonly canCreateClients = this.permissions.includes(PERMISSIONS.clientsCreate);
  /** Asignar actividades al prospecto: permiso de crear actividades o de editar prospectos. */
  readonly canAddActivity =
    this.permissions.includes(PERMISSIONS.activitiesCreate) || this.permissions.includes(PERMISSIONS.leadsUpdate);
  readonly canCompleteAny = this.permissions.includes(PERMISSIONS.activitiesComplete);
  readonly canCreateOpportunities = this.permissions.includes(PERMISSIONS.opportunitiesCreate);
  /** Configurar las etapas del pipeline de prospectos (misma pantalla que los de ventas). */
  readonly canConfigureStages = this.permissions.includes(PERMISSIONS.opportunitiesUpdate);
  readonly stageHints = STAGE_HINTS;
  /** Pipeline de prospectos de la empresa: sus etapas son las columnas del tablero. */
  readonly pipelineInfo = signal<LeadPipeline | null>(null);
  readonly stages = computed(() => this.pipelineInfo()?.stages ?? []);
  readonly workingStages = computed(() => this.stages().filter((s) => s.stage_type === 'normal'));
  readonly wonStage = computed(() => this.stages().find((s) => s.stage_type === 'won') ?? null);
  readonly lostStage = computed(() => this.stages().find((s) => s.stage_type === 'lost') ?? null);
  readonly activityTypes: [ActivityType, string][] = [
    ['call', 'Llamada'],
    ['email', 'Correo'],
    ['meeting', 'Reunión'],
    ['task', 'Tarea'],
  ];
  readonly statusLabels = LEAD_STATUS_LABELS;
  readonly sourceLabels = LEAD_SOURCE_LABELS;
  readonly sources = Object.entries(LEAD_SOURCE_LABELS) as [LeadSource, string][];
  readonly currencyOptions = CURRENCY_OPTIONS;

  readonly loading = signal(true);
  readonly error = signal('');
  readonly notice = signal('');
  readonly leads = signal<Lead[]>([]);
  readonly tab = signal<Tab>('open');
  readonly view = signal<View>(this.storedView());

  // Seguimiento: panel lateral del prospecto con sus actividades.
  readonly detail = signal<Lead | null>(null);
  readonly detailActivities = signal<Activity[]>([]);
  readonly detailLoading = signal(false);
  readonly detailError = signal('');
  readonly activityFormOpen = signal(false);
  readonly activityDraft = signal<ActivityDraft>(this.emptyActivity());
  readonly activitySaving = signal(false);
  // Arrastrar tarjetas entre etapas.
  readonly dragging = signal<Lead | null>(null);
  readonly dropTarget = signal<string | null>(null);
  readonly search = signal('');
  readonly users = signal<UserOption[]>([]);
  readonly clientList = signal<Client[]>([]);

  readonly dialog = signal<Dialog>(null);
  readonly editing = signal<Lead | null>(null);
  readonly busy = signal(false);
  readonly formError = signal('');
  readonly form = signal<LeadForm>(this.emptyForm());
  readonly discardReason = signal('');

  // Conversión
  readonly convertUseExisting = signal(false);
  readonly convertClientId = signal<string | null>(null);
  readonly convertCompany = signal('');
  readonly convertContact = signal('');
  readonly convertEmail = signal('');
  readonly convertPhone = signal('');
  readonly convertTaxId = signal('');
  readonly convertCreateOpportunity = signal(true);
  readonly convertOpportunityName = signal('');
  readonly convertAmount = signal<number | null>(null);
  readonly convertCloseDate = signal('');

  readonly ownerOptions = computed<ComboOption[]>(() => this.users().map((u) => ({ value: u.id, label: u.name })));
  readonly clientOptions = computed<ComboOption[]>(() =>
    this.clientList().map((c) => ({ value: c.id, label: c.company_name, hint: c.email })),
  );
  readonly counts = computed(() => {
    const all = this.leads();
    const last = this.workingStages().at(-1)?.id;
    return {
      open: all.filter((l) => l.status === 'open').length,
      /** En la última etapa de seguimiento: listos para convertir. */
      ready: all.filter((l) => l.status === 'open' && last && this.stageOf(l) === last).length,
      converted: all.filter((l) => l.status === 'converted').length,
      discarded: all.filter((l) => l.status === 'discarded').length,
      all: all.length,
    };
  });
  /** Prospectos por etapa, respetando la búsqueda. */
  readonly board = computed(() => {
    const term = this.search().trim().toLocaleLowerCase('es');
    const columns = new Map<string, Lead[]>(this.stages().map((s) => [s.id, []]));
    for (const lead of this.leads()) {
      if (term && !`${lead.full_name} ${lead.company_name ?? ''} ${lead.email ?? ''}`.toLocaleLowerCase('es').includes(term)) continue;
      const stage = this.stageOf(lead);
      if (stage) columns.get(stage)?.push(lead);
    }
    return columns;
  });
  readonly visible = computed(() => {
    const tab = this.tab();
    const term = this.search().trim().toLocaleLowerCase('es');
    return this.leads().filter(
      (l) =>
        (tab === 'all' || l.status === tab) &&
        (!term || `${l.full_name} ${l.company_name ?? ''} ${l.email ?? ''}`.toLocaleLowerCase('es').includes(term)),
    );
  });

  constructor() {
    this.service.pipeline().subscribe({
      next: (pipeline) => this.pipelineInfo.set(pipeline),
      error: () => this.error.set('No fue posible consultar el pipeline de prospectos.'),
    });
    this.load();
    inject(UserOptionsService).options().subscribe({ next: (u) => this.users.set(u) });
    // `?prospecto=<id>`: abre el seguimiento de ese prospecto (p. ej. desde Actividades).
    const sub = this.route.queryParamMap.subscribe((params) => {
      const id = params.get('prospecto');
      if (!id) return;
      void this.router.navigate([], { relativeTo: this.route, queryParams: { prospecto: null }, queryParamsHandling: 'merge', replaceUrl: true });
      const lead = this.leads().find((l) => l.id === id);
      if (lead) this.openDetail(lead);
      else this.pendingDetailId = id;
    });
    inject(DestroyRef).onDestroy(() => sub.unsubscribe());
  }
  private pendingDetailId: string | null = null;

  load(): void {
    this.service.list().subscribe({
      next: (rows) => {
        this.leads.set(rows);
        this.loading.set(false);
        const pending = this.pendingDetailId && rows.find((l) => l.id === this.pendingDetailId);
        this.pendingDetailId = null;
        if (pending) this.openDetail(pending);
      },
      error: () => {
        this.loading.set(false);
        this.error.set('No fue posible consultar los prospectos.');
      },
    });
  }

  value(event: Event): string {
    return (event.target as HTMLInputElement).value;
  }

  money(lead: Lead): string {
    return lead.estimated_amount === null ? '—' : formatMoney(lead.estimated_amount, lead.currency);
  }

  private emptyForm(): LeadForm {
    return {
      full_name: '', company_name: '', email: '', phone: '', job_title: '', source: 'web',
      owner_user_id: this.session?.id ?? '', estimated_amount: '', currency: this.session?.tenant_currency ?? 'MXN', notes: '',
    };
  }

  set(field: keyof LeadForm, value: string): void {
    this.form.update((f) => ({ ...f, [field]: value }));
  }

  openForm(lead?: Lead): void {
    this.editing.set(lead ?? null);
    this.formError.set('');
    this.form.set(
      lead
        ? {
            full_name: lead.full_name, company_name: lead.company_name ?? '', email: lead.email ?? '',
            phone: lead.phone ?? '', job_title: lead.job_title ?? '', source: lead.source,
            owner_user_id: lead.owner_user_id, estimated_amount: lead.estimated_amount === null ? '' : String(Number(lead.estimated_amount)),
            currency: lead.currency, notes: lead.notes ?? '',
          }
        : this.emptyForm(),
    );
    this.dialog.set('form');
  }

  save(): void {
    const f = this.form();
    if (f.full_name.trim().length < 2) return this.formError.set('Escribe el nombre del prospecto.');
    if (f.email && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(f.email.trim())) return this.formError.set('El correo no es válido.');
    if (f.estimated_amount && !(Number(f.estimated_amount) >= 0)) return this.formError.set('El monto debe ser un número positivo.');
    this.busy.set(true);
    this.service
      .save(
        {
          full_name: f.full_name.trim(), company_name: f.company_name.trim() || null, email: f.email.trim() || null,
          phone: f.phone.trim() || null, job_title: f.job_title.trim() || null, source: f.source,
          owner_user_id: f.owner_user_id || null,
          estimated_amount: f.estimated_amount === '' ? null : Number(f.estimated_amount),
          currency: f.currency || null, notes: f.notes.trim() || null,
        },
        this.editing()?.id,
      )
      .subscribe({
        next: (lead) => {
          this.busy.set(false);
          this.dialog.set(null);
          this.leads.update((rows) => (this.editing() ? rows.map((r) => (r.id === lead.id ? lead : r)) : [lead, ...rows]));
          this.notice.set(this.editing() ? 'Prospecto actualizado.' : `Prospecto «${lead.full_name}» registrado.`);
        },
        error: (e: HttpErrorResponse) => {
          this.busy.set(false);
          this.formError.set(e.error?.detail?.message ?? 'No fue posible guardar el prospecto.');
        },
      });
  }

  /** Abre el diálogo para descartar el prospecto con su motivo. */
  discard(lead: Lead): void {
    this.editing.set(lead);
    this.discardReason.set('');
    this.formError.set('');
    this.dialog.set('discard');
  }

  /** Reactiva un prospecto descartado: vuelve a la primera etapa del pipeline. */
  reactivate(lead: Lead): void {
    this.service.setStatus(lead.id, 'open').subscribe({
      next: (updated) => {
        this.replace(updated);
        this.notice.set(`«${updated.full_name}» volvió al seguimiento en ${updated.stage_name ?? 'la primera etapa'}.`);
      },
      error: (e: HttpErrorResponse) => this.error.set(e.error?.detail?.message ?? 'No fue posible reactivar el prospecto.'),
    });
  }

  /** Lista: «Mover a…» una etapa de seguimiento o «Descartar…». */
  pickStage(lead: Lead, value: string): void {
    if (!value) return;
    if (value === 'discard') return this.discard(lead);
    const stage = this.stages().find((s) => s.id === value);
    if (stage) this.moveTo(lead, stage);
  }

  confirmDiscard(): void {
    const lead = this.editing();
    const reason = this.discardReason().trim();
    if (!lead) return;
    if (reason.length < 3) return this.formError.set('Indica por qué se descarta.');
    this.busy.set(true);
    this.service.setStatus(lead.id, 'discarded', reason).subscribe({
      next: (updated) => {
        this.busy.set(false);
        this.dialog.set(null);
        this.replace(updated);
      },
      error: () => {
        this.busy.set(false);
        this.formError.set('No fue posible descartar el prospecto.');
      },
    });
  }

  openConvert(lead: Lead): void {
    this.editing.set(lead);
    this.formError.set('');
    this.convertUseExisting.set(!this.canCreateClients);
    this.convertClientId.set(null);
    this.convertCompany.set(lead.company_name ?? lead.full_name);
    this.convertContact.set(lead.full_name);
    this.convertEmail.set(lead.email ?? '');
    this.convertPhone.set(lead.phone ?? '');
    this.convertTaxId.set('');
    // El pipeline de prospectos termina en el cliente; la oportunidad es opcional.
    this.convertCreateOpportunity.set(false);
    this.convertOpportunityName.set(`Oportunidad ${lead.company_name ?? lead.full_name}`);
    this.convertAmount.set(lead.estimated_amount === null ? null : Number(lead.estimated_amount));
    this.convertCloseDate.set('');
    if (!this.clientList().length) this.clients.list().subscribe({ next: (c) => this.clientList.set(c), error: () => undefined });
    // Si el correo ya es de un cliente, se sugiere usarlo.
    this.dialog.set('convert');
  }

  confirmConvert(): void {
    const lead = this.editing();
    if (!lead) return;
    const existing = this.convertUseExisting();
    if (existing && !this.convertClientId()) return this.formError.set('Elige el cliente.');
    if (!existing && (!this.convertCompany().trim() || !this.convertContact().trim() || !this.convertEmail().trim())) {
      return this.formError.set('Para el cliente nuevo se necesitan empresa, contacto y correo.');
    }
    if (this.convertCreateOpportunity() && !this.convertOpportunityName().trim()) {
      return this.formError.set('Escribe el nombre de la oportunidad.');
    }
    this.busy.set(true);
    this.formError.set('');
    this.service
      .convert(lead.id, {
        client_id: existing ? this.convertClientId() : null,
        company_name: existing ? null : this.convertCompany().trim(),
        contact_name: existing ? null : this.convertContact().trim(),
        email: existing ? null : this.convertEmail().trim(),
        phone: existing ? null : this.convertPhone().trim() || null,
        tax_id: existing ? null : this.convertTaxId().trim() || null,
        create_opportunity: this.convertCreateOpportunity(),
        opportunity_name: this.convertCreateOpportunity() ? this.convertOpportunityName().trim() : null,
        amount: this.convertAmount(),
        currency: lead.currency,
        expected_close_date: this.convertCloseDate() || null,
      })
      .subscribe({
        next: (updated) => {
          this.busy.set(false);
          this.dialog.set(null);
          this.replace(updated);
          if (this.detail()?.id === updated.id) this.loadDetailActivities(updated.id);
          this.notice.set(
            updated.converted_opportunity_id
              ? `«${updated.full_name}» ya es cliente y tiene una oportunidad en el pipeline.`
              : `«${updated.full_name}» ya es cliente.`,
          );
        },
        error: (e: HttpErrorResponse) => {
          this.busy.set(false);
          const code = e.error?.detail?.code;
          if (code === 'CLIENT_EMAIL_EXISTS') {
            this.convertUseExisting.set(true);
            const match = this.clientList().find((c) => c.email.toLowerCase() === this.convertEmail().trim().toLowerCase());
            if (match) this.convertClientId.set(match.id);
          }
          this.formError.set(e.error?.detail?.message ?? 'No fue posible convertir el prospecto.');
        },
      });
  }

  goToOpportunity(lead: Lead): void {
    void this.router.navigate(['/panel/oportunidades'], { queryParams: { oportunidad: lead.converted_opportunity_id } });
  }

  private replace(lead: Lead): void {
    this.leads.update((rows) => rows.map((r) => (r.id === lead.id ? lead : r)));
    if (this.detail()?.id === lead.id) this.detail.set(lead);
  }

  // --- Vista pipeline ------------------------------------------------------

  setView(view: View): void {
    this.view.set(view);
    try {
      localStorage.setItem('flowdesk.leads.view', view);
    } catch {
      /* almacenamiento no disponible: solo no se recuerda */
    }
  }

  private storedView(): View {
    try {
      return localStorage.getItem('flowdesk.leads.view') === 'list' ? 'list' : 'pipeline';
    } catch {
      return 'pipeline';
    }
  }

  column(stageId: string): Lead[] {
    return this.board().get(stageId) ?? [];
  }

  /** Columna del prospecto; si su etapa ya no está activa, la que corresponde a su estado. */
  stageOf(lead: Lead): string | null {
    if (lead.stage_id && this.stages().some((s) => s.id === lead.stage_id)) return lead.stage_id;
    if (lead.status === 'converted') return this.wonStage()?.id ?? null;
    if (lead.status === 'discarded') return this.lostStage()?.id ?? null;
    return this.workingStages()[0]?.id ?? null;
  }

  /** Siguiente etapa de seguimiento (null en la última: toca convertir o descartar). */
  nextStage(lead: Lead): LeadStage | null {
    if (lead.status !== 'open') return null;
    const working = this.workingStages();
    const index = working.findIndex((s) => s.id === this.stageOf(lead));
    return index >= 0 && index < working.length - 1 ? working[index + 1] : null;
  }

  /** Posición del prospecto en las etapas de seguimiento (cerrados = después de todas). */
  stageIndex(lead: Lead): number {
    const working = this.workingStages();
    const index = working.findIndex((s) => s.id === this.stageOf(lead));
    return lead.status !== 'open' || index === -1 ? working.length : index;
  }

  isClosed(lead: Lead): boolean {
    return lead.status === 'converted' || lead.status === 'discarded';
  }

  /** Mueve el prospecto a otra etapa: convertir y descartar abren su diálogo. */
  moveTo(lead: Lead, stage: LeadStage): void {
    if (this.stageOf(lead) === stage.id || lead.status === 'converted') return;
    if (stage.stage_type === 'won') {
      if (lead.status === 'discarded') this.error.set('Reactiva el prospecto antes de convertirlo en cliente.');
      else if (this.canConvert) this.openConvert(lead);
      return;
    }
    if (!this.canUpdate) return;
    if (stage.stage_type === 'lost') return this.discard(lead);
    this.service.setStage(lead.id, stage.id).subscribe({
      next: (updated) => {
        this.replace(updated);
        this.notice.set(`«${updated.full_name}» pasó a ${updated.stage_name}.`);
      },
      error: (e: HttpErrorResponse) => this.error.set(e.error?.detail?.message ?? 'No fue posible cambiar la etapa.'),
    });
  }

  canDrag(lead: Lead): boolean {
    return lead.status !== 'converted' && (this.canUpdate || this.canConvert);
  }

  onDragStart(event: DragEvent, lead: Lead): void {
    if (!this.canDrag(lead)) return;
    this.dragging.set(lead);
    event.dataTransfer?.setData('text/plain', lead.id);
    if (event.dataTransfer) event.dataTransfer.effectAllowed = 'move';
  }

  onDragOver(event: DragEvent, stage: LeadStage): void {
    const lead = this.dragging();
    if (!lead || this.stageOf(lead) === stage.id) return;
    event.preventDefault();
    if (event.dataTransfer) event.dataTransfer.dropEffect = 'move';
    this.dropTarget.set(stage.id);
  }

  onDragLeave(stage: LeadStage): void {
    if (this.dropTarget() === stage.id) this.dropTarget.set(null);
  }

  onDrop(event: DragEvent, stage: LeadStage): void {
    event.preventDefault();
    const lead = this.dragging();
    this.dragging.set(null);
    this.dropTarget.set(null);
    if (lead) this.moveTo(lead, stage);
  }

  onDragEnd(): void {
    this.dragging.set(null);
    this.dropTarget.set(null);
  }

  // --- Seguimiento (panel del prospecto) -----------------------------------

  openDetail(lead: Lead): void {
    this.detail.set(lead);
    this.detailError.set('');
    this.activityFormOpen.set(false);
    this.loadDetailActivities(lead.id);
  }

  closeDetail(): void {
    this.detail.set(null);
    this.detailActivities.set([]);
  }

  private loadDetailActivities(leadId: string): void {
    this.detailLoading.set(true);
    this.activityService.listForLead(leadId).subscribe({
      next: (rows) => {
        if (this.detail()?.id !== leadId) return;
        this.detailActivities.set(rows);
        this.detailLoading.set(false);
      },
      error: () => {
        this.detailLoading.set(false);
        this.detailError.set('No fue posible consultar las actividades del prospecto.');
      },
    });
  }

  private emptyActivity(): ActivityDraft {
    const tomorrow = new Date(Date.now() + 24 * 60 * 60 * 1000);
    tomorrow.setHours(10, 0, 0, 0);
    const pad = (n: number) => String(n).padStart(2, '0');
    const local = `${tomorrow.getFullYear()}-${pad(tomorrow.getMonth() + 1)}-${pad(tomorrow.getDate())}T10:00`;
    return { activity_type: 'call', title: '', scheduled_at: local, owner_user_id: this.session?.id ?? '', description: '' };
  }

  openActivityForm(): void {
    const lead = this.detail();
    this.activityDraft.set({ ...this.emptyActivity(), owner_user_id: lead?.owner_user_id ?? this.session?.id ?? '' });
    this.detailError.set('');
    this.activityFormOpen.set(true);
  }

  setActivity(field: keyof ActivityDraft, value: string): void {
    this.activityDraft.update((d) => ({ ...d, [field]: value }));
  }

  saveActivity(): void {
    const lead = this.detail();
    const d = this.activityDraft();
    if (!lead) return;
    if (d.title.trim().length < 3) return this.detailError.set('Escribe un título de al menos 3 caracteres.');
    if (!d.scheduled_at) return this.detailError.set('Indica la fecha y hora de la actividad.');
    if (!d.owner_user_id) return this.detailError.set('Elige al responsable.');
    this.activitySaving.set(true);
    this.detailError.set('');
    this.activityService
      .save({
        client_id: null,
        lead_id: lead.id,
        opportunity_id: null,
        owner_user_id: d.owner_user_id,
        activity_type: d.activity_type,
        title: d.title.trim(),
        description: d.description.trim() || null,
        scheduled_at: new Date(d.scheduled_at).toISOString(),
      })
      .subscribe({
        next: () => {
          this.activitySaving.set(false);
          this.activityFormOpen.set(false);
          this.loadDetailActivities(lead.id);
          this.refreshLead(lead.id);
        },
        error: () => {
          this.activitySaving.set(false);
          this.detailError.set('No fue posible guardar la actividad.');
        },
      });
  }

  canChangeActivity(activity: Activity): boolean {
    return this.canCompleteAny || activity.owner_user_id === this.session?.id;
  }

  setActivityStatus(activity: Activity, status: ActivityStatus): void {
    this.activityService.updateStatus(activity.id, status).subscribe({
      next: (updated) => {
        this.detailActivities.update((rows) => rows.map((r) => (r.id === updated.id ? updated : r)));
        const lead = this.detail();
        if (lead) this.refreshLead(lead.id);
      },
      error: () => this.detailError.set('No fue posible actualizar la actividad.'),
    });
  }

  /** Vuelve a leer el prospecto para actualizar su contador de actividades. */
  private refreshLead(id: string): void {
    this.service.get(id).subscribe({ next: (lead) => this.replace(lead), error: () => undefined });
  }

  activityTypeLabel(type: ActivityType): string {
    return { call: 'Llamada', email: 'Correo', meeting: 'Reunión', task: 'Tarea' }[type];
  }

  activityStatusLabel(status: ActivityStatus): string {
    return { pending: 'Pendiente', completed: 'Completada', cancelled: 'Cancelada' }[status];
  }

  dateTime(value: string): string {
    return new Intl.DateTimeFormat('es-MX', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value));
  }

  overdue(value: string | null): boolean {
    return Boolean(value && new Date(value) < new Date());
  }

  export(): void {
    downloadCsv(
      `prospectos-${localToday()}.csv`,
      this.visible().map((l) => ({
        nombre: l.full_name, empresa: l.company_name ?? '', correo: l.email ?? '', telefono: l.phone ?? '',
        origen: LEAD_SOURCE_LABELS[l.source], etapa: l.stage_name ?? '', estado: LEAD_STATUS_LABELS[l.status],
        motivo_descarte: l.discard_reason ?? '', responsable: l.owner_name,
        monto_estimado: l.estimated_amount ?? '', moneda: l.currency, registrado: l.created_at.slice(0, 10),
      })),
    );
  }
}
