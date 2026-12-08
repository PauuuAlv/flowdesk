import { Component, DestroyRef, inject, signal } from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { ActivatedRoute, RouterLink } from '@angular/router';

import { SubscriptionPayment } from '../../core/models/tenant-plan.models';
import { TenantPlanService } from '../../core/services/tenant-plan.service';

@Component({
  selector: 'app-payment-result-page',
  imports: [RouterLink],
  templateUrl: './payment-result-page.html',
  styleUrl: './payment-result-page.scss',
})
export class PaymentResultPage {
  private readonly route = inject(ActivatedRoute);
  private readonly service = inject(TenantPlanService);
  private readonly destroyRef = inject(DestroyRef);
  private attempts = 0;
  protected readonly loading = signal(true);
  protected readonly payment = signal<SubscriptionPayment | null>(null);
  protected readonly error = signal('');
  protected readonly returnStatus = this.route.snapshot.queryParamMap.get('pago');
  private readonly paymentId = this.route.snapshot.queryParamMap.get('referencia');

  constructor() {
    if (!this.paymentId) {
      this.loading.set(false);
      this.error.set('No encontramos la referencia del pago. Puedes revisar su estado en Plan y uso.');
      return;
    }
    this.verify();
  }

  protected money(cents: number): string {
    return new Intl.NumberFormat('es-MX', { style: 'currency', currency: 'MXN' }).format(cents / 100);
  }
  protected planName(key: string): string {
    return { basic: 'Básico', professional: 'Profesional', enterprise: 'Empresarial' }[key] ?? key;
  }
  protected cycle(value: string): string { return value === 'annual' ? 'Anual' : 'Mensual'; }
  protected retry(): void { this.attempts = 0; this.loading.set(true); this.error.set(''); this.verify(); }

  private verify(): void {
    if (!this.paymentId) return;
    this.attempts += 1;
    this.service.getPayment(this.paymentId)
      .pipe(takeUntilDestroyed(this.destroyRef))
      .subscribe({
        next: (payment) => {
          this.payment.set(payment);
          if (payment.status === 'pending' && this.attempts < 6) {
            setTimeout(() => this.verify(), 2000);
          } else {
            this.loading.set(false);
          }
        },
        error: () => {
          this.loading.set(false);
          this.error.set('No fue posible verificar el pago. Consulta Plan y uso antes de intentarlo nuevamente.');
        },
      });
  }
}
