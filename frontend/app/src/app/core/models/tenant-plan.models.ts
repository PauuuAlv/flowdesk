import { SaaSPlanKey, SubscriptionStatus } from './auth.models';

export interface TenantPlanOption {
  key: SaaSPlanKey;
  name: string;
  max_users: number;
  max_clients: number;
  max_products: number;
  features: string[];
  monthly_price_mxn: number;
  annual_price_mxn: number;
  included_users: number;
  is_active: boolean;
}
export interface SubscriptionPayment {
  id: string;
  plan_key: SaaSPlanKey;
  billing_cycle: 'monthly' | 'annual';
  amount_mxn: number;
  status: 'pending' | 'paid' | 'failed';
  provider: string;
  paid_at: string | null;
  created_at: string;
}
export interface PlanChangeRequest {
  id: string;
  tenant_id: string;
  tenant_name: string;
  requested_by_name: string;
  requested_by_email: string;
  current_plan_key: SaaSPlanKey;
  requested_plan_key: SaaSPlanKey;
  status: 'pending' | 'approved' | 'rejected';
  note: string | null;
  created_at: string;
}
export interface TenantPlan {
  plan_key: SaaSPlanKey;
  plan_name: string;
  subscription_status: SubscriptionStatus;
  subscription_started_at: string;
  subscription_renews_at: string | null;
  billing_email: string | null;
  billing_cycle: 'monthly' | 'annual';
  trial_ends_at: string | null;
  grace_ends_at: string | null;
  cancel_at_period_end: boolean;
  max_users: number;
  max_clients: number;
  max_products: number;
  usage: { users: number; clients: number; products: number };
  plans: TenantPlanOption[];
  current_request: PlanChangeRequest | null;
  recent_payments: SubscriptionPayment[];
  payment_provider_enabled: boolean;
  payment_simulation_enabled: boolean;
}
export interface SubscriptionCheckout {
  payment_id: string;
  checkout_url: string;
  provider: 'mercado_pago';
}
