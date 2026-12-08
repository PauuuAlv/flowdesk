import { Component, inject, signal } from '@angular/core';
import { FormBuilder, ReactiveFormsModule, Validators } from '@angular/forms';

import { SaaSPlan, SaaSPlanKey } from '../../../core/models/auth.models';
import { PLATFORM_PERMISSIONS } from '../../../core/models/platform-access.models';
import { AuthService } from '../../../core/services/auth.service';
import { PlatformAccessService } from '../../../core/services/platform-access.service';

@Component({
  selector: 'app-platform-plans-page',
  imports: [ReactiveFormsModule],
  templateUrl: './platform-plans-page.html',
  styleUrl: './platform-plans-page.scss',
})
export class PlatformPlansPage {
  private readonly service = inject(AuthService);
  private readonly access = inject(PlatformAccessService);
  private readonly fb = inject(FormBuilder);
  protected readonly plans = signal<SaaSPlan[]>([]);
  protected readonly loading = signal(true);
  protected readonly saving = signal(false);
  protected readonly error = signal('');
  protected readonly success = signal('');
  protected readonly editing = signal<SaaSPlanKey | null>(null);
  protected readonly form = this.fb.nonNullable.group({
    name: ['', [Validators.required, Validators.minLength(2), Validators.maxLength(80)]],
    monthly_price: [0, [Validators.required, Validators.min(0)]],
    annual_price: [0, [Validators.required, Validators.min(0)]],
    included_users: [1, [Validators.required, Validators.min(1)]],
    max_users: [1, [Validators.required, Validators.min(1)]],
    max_clients: [1, [Validators.required, Validators.min(1)]],
    max_products: [1, [Validators.required, Validators.min(1)]],
    features: ['', [Validators.required, Validators.maxLength(1500)]],
    is_active: [true],
  });

  constructor() { this.load(); }

  protected number(value: number): string { return new Intl.NumberFormat('es-MX').format(value); }
  protected canUpdate(): boolean { return this.access.can(PLATFORM_PERMISSIONS.plansUpdate); }
  protected money(value: number): string {
    return new Intl.NumberFormat('es-MX', { style: 'currency', currency: 'MXN', maximumFractionDigits: 0 }).format(value / 100);
  }
  protected edit(plan: SaaSPlan): void {
    this.editing.set(plan.key); this.error.set(''); this.success.set('');
    this.form.setValue({
      name: plan.name,
      monthly_price: plan.monthly_price_mxn / 100,
      annual_price: plan.annual_price_mxn / 100,
      included_users: plan.included_users,
      max_users: plan.max_users,
      max_clients: plan.max_clients,
      max_products: plan.max_products,
      features: plan.features.join('\n'),
      is_active: plan.is_active,
    });
    setTimeout(() => document.getElementById('editar-plan')?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
  }
  protected cancel(): void { this.editing.set(null); this.form.reset(); }
  protected save(): void {
    const key = this.editing();
    if (!key || this.form.invalid || this.saving()) { this.form.markAllAsTouched(); return; }
    const value = this.form.getRawValue();
    const features = value.features.split('\n').map((item) => item.trim()).filter(Boolean);
    if (!features.length || value.included_users > value.max_users) {
      this.error.set(value.included_users > value.max_users
        ? 'Los usuarios incluidos no pueden superar el límite de usuarios.'
        : 'Agrega por lo menos una función al plan.');
      return;
    }
    this.saving.set(true); this.error.set(''); this.success.set('');
    this.service.updateSaaSPlan(key, {
      name: value.name.trim(),
      monthly_price_mxn: Math.round(value.monthly_price * 100),
      annual_price_mxn: Math.round(value.annual_price * 100),
      included_users: value.included_users,
      max_users: value.max_users,
      max_clients: value.max_clients,
      max_products: value.max_products,
      features,
      is_active: value.is_active,
    }).subscribe({
      next: (updated) => {
        this.plans.update((plans) => plans.map((plan) => plan.key === updated.key ? updated : plan));
        this.success.set(`El plan ${updated.name} se actualizó correctamente.`);
        this.saving.set(false); this.editing.set(null);
      },
      error: (response) => {
        this.error.set(response.error?.detail || 'No fue posible actualizar el plan.');
        this.saving.set(false);
      },
    });
  }
  private load(): void {
    this.service.listSaaSPlans().subscribe({
      next: (items) => { this.plans.set(items); this.loading.set(false); },
      error: () => { this.error.set('No fue posible consultar los planes.'); this.loading.set(false); },
    });
  }
}
