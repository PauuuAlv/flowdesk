import { Component, computed, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';

import { SaaSPlanKey } from '../../core/models/auth.models';
import { TenantPlan } from '../../core/models/tenant-plan.models';
import { SessionService } from '../../core/services/session.service';
import { TenantPlanService } from '../../core/services/tenant-plan.service';
import { Combobox, ComboOption } from '../../shared/ui/combobox/combobox';

@Component({
  selector: 'app-tenant-plan-page',
  imports: [ReactiveFormsModule, Combobox],
  templateUrl: './tenant-plan-page.html',
  styleUrl: './tenant-plan-page.scss',
})
export class TenantPlanPage {
  private readonly service = inject(TenantPlanService);
  private readonly session = inject(SessionService);
  private readonly fb = inject(FormBuilder);
  protected readonly data = signal<TenantPlan | null>(null);
  protected readonly loading = signal(true);
  protected readonly sending = signal(false);
  protected readonly paying = signal(false);
  protected readonly billingCycle = signal<'monthly' | 'annual'>('monthly');
  protected readonly error = signal('');
  protected readonly success = signal('');
  protected readonly canRequest = this.session.getUser()?.role === 'admin';
  protected readonly form = this.fb.nonNullable.group({
    requested_plan_key: ['' as SaaSPlanKey, Validators.required],
    note: ['', Validators.maxLength(500)],
  });
  /** El plan Empresarial se cotiza y revisa de forma personalizada. */
  protected readonly planOptions = computed<ComboOption[]>(() => {
    const plan = this.data();
    if (!plan) return [];
    return plan.plans
      .filter((option) => option.key === 'enterprise' && option.key !== plan.plan_key)
      .map((option) => ({ value: option.key, label: option.name, hint: `${this.number(option.max_users)} usuarios` }));
  });

  constructor() { this.load(); }
  protected percent(value: number, limit: number): number { return Math.min(100, Math.round(value / Math.max(1, limit) * 100)); }
  protected number(value: number): string { return new Intl.NumberFormat('es-MX').format(value); }
  protected date(value: string | null): string { return value ? new Intl.DateTimeFormat('es-MX',{dateStyle:'long'}).format(new Date(value)) : 'Sin fecha definida'; }
  protected status(value: string): string { return {trial:'Prueba',active:'Activo',payment_pending:'Pago pendiente',grace_period:'Periodo de gracia',expired:'Vencido',suspended:'Suspendido',cancelled:'Cancelado'}[value] ?? value; }
  protected money(cents: number): string { return new Intl.NumberFormat('es-MX',{style:'currency',currency:'MXN',maximumFractionDigits:0}).format(cents/100); }
  protected cycleLabel(value: string): string { return value === 'annual' ? 'Anual' : 'Mensual'; }
  protected price(plan: TenantPlan['plans'][number]): number { return this.billingCycle() === 'annual' ? plan.annual_price_mxn : plan.monthly_price_mxn; }
  protected isDowngrade(target: SaaSPlanKey): boolean {
    const current = this.data()?.plan_key;
    const levels: Record<SaaSPlanKey, number> = { basic: 1, professional: 2, enterprise: 3 };
    return current ? levels[target] < levels[current] : false;
  }
  protected downgradeUnavailable(target: SaaSPlanKey): boolean {
    const plan = this.data();
    return !!plan && this.isDowngrade(target) && plan.subscription_status === 'active'
      && !!plan.subscription_renews_at && new Date(plan.subscription_renews_at) > new Date();
  }
  protected actionLabel(target: SaaSPlanKey): string {
    const plan = this.data();
    if (target === plan?.plan_key) return 'Renovar este plan';
    if (this.downgradeUnavailable(target)) return 'Disponible en tu renovación';
    return this.isDowngrade(target) ? 'Cambiar al finalizar el periodo' : 'Pagar y activar';
  }
  protected simulate(planKey: SaaSPlanKey, result: 'approved' | 'declined'): void {
    if (this.paying()) return;
    this.paying.set(true); this.error.set(''); this.success.set('');
    this.service.simulatePayment(planKey, this.billingCycle(), result).subscribe({
      next: () => { this.success.set(result === 'approved' ? 'Pago simulado aprobado. La suscripción quedó activa.' : 'El pago fue rechazado y comenzó el periodo de gracia.'); this.paying.set(false); this.load(); },
      error: () => { this.error.set('No fue posible completar la simulación del pago.'); this.paying.set(false); },
    });
  }
  protected checkout(planKey: SaaSPlanKey): void {
    if (this.paying()) return;
    this.paying.set(true); this.error.set(''); this.success.set('');
    this.service.createCheckout(planKey, this.billingCycle()).subscribe({
      next: (checkout) => { window.location.assign(checkout.checkout_url); },
      error: (response) => {
        this.error.set(response.error?.detail || (response.status === 503
          ? 'Mercado Pago todavía no está configurado o no está disponible.'
          : 'No fue posible iniciar el pago.'));
        this.paying.set(false);
      },
    });
  }
  protected planName(key: string): string { return this.data()?.plans.find((x) => x.key === key)?.name ?? key; }
  protected selectPlan(key: SaaSPlanKey): void { this.form.controls.requested_plan_key.setValue(key); document.getElementById('solicitar-plan')?.scrollIntoView({behavior:'smooth'}); }
  protected submit(): void {
    const data = this.data(); if (!data || this.form.invalid || data.current_request) return;
    this.sending.set(true); this.error.set(''); this.success.set('');
    const value = this.form.getRawValue();
    this.service.requestChange(value.requested_plan_key, value.note.trim() || null).subscribe({
      next: (request) => { this.data.update((current) => current ? {...current,current_request:request} : current); this.success.set('La solicitud fue enviada al administrador de Flowdesk.'); this.sending.set(false); },
      error: (response) => { this.error.set(response.error?.detail || (response.status===409?'Ya existe una solicitud pendiente o seleccionaste tu plan actual.':'No fue posible enviar la solicitud.')); this.sending.set(false); },
    });
  }
  private load(): void { this.service.get().subscribe({next:(x)=>{this.data.set(x);this.billingCycle.set(x.billing_cycle);this.loading.set(false)},error:()=>{this.error.set('No fue posible consultar el plan de tu empresa.');this.loading.set(false)}}); }
}
