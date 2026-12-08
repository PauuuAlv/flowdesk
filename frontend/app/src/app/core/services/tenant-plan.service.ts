import { HttpClient } from '@angular/common/http';
import { inject, Injectable } from '@angular/core';
import { Observable } from 'rxjs';

import { SaaSPlanKey } from '../models/auth.models';
import { PlanChangeRequest, SubscriptionCheckout, SubscriptionPayment, TenantPlan } from '../models/tenant-plan.models';

@Injectable({ providedIn: 'root' })
export class TenantPlanService {
  private readonly http = inject(HttpClient);
  get(): Observable<TenantPlan> { return this.http.get<TenantPlan>('/api/tenant-plan'); }
  requestChange(requested_plan_key: SaaSPlanKey, note: string | null): Observable<PlanChangeRequest> {
    return this.http.post<PlanChangeRequest>('/api/tenant-plan/change-requests', { requested_plan_key, note });
  }
  simulatePayment(plan_key: SaaSPlanKey, billing_cycle: 'monthly' | 'annual', result: 'approved' | 'declined'): Observable<SubscriptionPayment> {
    return this.http.post<SubscriptionPayment>('/api/tenant-plan/simulate-payment', { plan_key, billing_cycle, result });
  }
  createCheckout(plan_key: SaaSPlanKey, billing_cycle: 'monthly' | 'annual'): Observable<SubscriptionCheckout> {
    return this.http.post<SubscriptionCheckout>('/api/tenant-plan/checkout', { plan_key, billing_cycle });
  }
  getPayment(paymentId: string): Observable<SubscriptionPayment> {
    return this.http.get<SubscriptionPayment>(`/api/tenant-plan/payments/${paymentId}`);
  }
}
