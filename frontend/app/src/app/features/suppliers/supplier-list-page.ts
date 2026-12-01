import { DataTransfer } from '../../shared/ui/data-transfer/data-transfer';
import { Component, computed, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';

import { PERMISSIONS } from '../../core/models/permission.models';
import { paymentTermsLabel, Supplier, SupplierStatus } from '../../core/models/supplier.models';
import { SessionService } from '../../core/services/session.service';
import { SupplierService } from '../../core/services/supplier.service';
import { MultiSelect } from '../../shared/ui/multi-select/multi-select';

@Component({
  selector: 'app-supplier-list-page',
  imports: [RouterLink, MultiSelect, DataTransfer],
  templateUrl: './supplier-list-page.html',
  // Mismo diseño de tarjetas que la lista de clientes.
  styleUrl: '../clients/client-list-page.scss',
})
export class SupplierListPage {
  private readonly supplierService = inject(SupplierService);
  private readonly user = inject(SessionService).getUser();

  protected readonly suppliers = signal<Supplier[]>([]);
  protected readonly loading = signal(true);
  protected readonly processing = signal(false);
  protected readonly errorMessage = signal('');
  protected readonly successMessage = signal('');
  protected readonly search = signal('');
  protected readonly statusFilter = signal<SupplierStatus[]>([]); // vacío = todos
  protected readonly supplierToToggle = signal<Supplier | null>(null);

  protected readonly canCreate = this.hasPermission(PERMISSIONS.suppliersCreate);
  protected readonly canUpdate = this.hasPermission(PERMISSIONS.suppliersUpdate);
  protected readonly canDelete = this.hasPermission(PERMISSIONS.suppliersDelete);
  protected readonly paymentTermsLabel = paymentTermsLabel;

  protected readonly filteredSuppliers = computed(() => {
    const term = this.search().trim().toLowerCase();
    const status = this.statusFilter();
    return this.suppliers().filter((supplier) => {
      const content = [supplier.company_name, supplier.contact_name, supplier.email, supplier.tax_id]
        .filter(Boolean)
        .join(' ')
        .toLowerCase();
      return (!term || content.includes(term)) && (!status.length || status.includes(supplier.status));
    });
  });

  constructor() {
    this.load();
  }

  protected load(): void {
    this.loading.set(true);
    this.errorMessage.set('');
    this.supplierService.list().subscribe({
      next: (suppliers) => {
        this.suppliers.set(suppliers);
        this.loading.set(false);
      },
      error: () => {
        this.loading.set(false);
        this.errorMessage.set('No fue posible consultar los proveedores. Intenta nuevamente.');
      },
    });
  }

  protected updateSearch(event: Event): void {
    this.search.set((event.target as HTMLInputElement).value);
  }

  protected updateStatusFilter(values: string[]): void {
    this.statusFilter.set(values as SupplierStatus[]);
  }

  protected confirmStatusChange(): void {
    const supplier = this.supplierToToggle();
    if (!supplier) return;
    const newStatus: SupplierStatus = supplier.status === 'active' ? 'inactive' : 'active';
    this.processing.set(true);
    this.errorMessage.set('');
    this.supplierService.updateStatus(supplier.id, newStatus).subscribe({
      next: (updated) => {
        this.processing.set(false);
        this.supplierToToggle.set(null);
        this.suppliers.update((items) => items.map((item) => (item.id === updated.id ? updated : item)));
        this.successMessage.set(
          `${updated.company_name} quedó ${updated.status === 'active' ? 'activo' : 'inactivo'}.`,
        );
      },
      error: () => {
        this.processing.set(false);
        this.supplierToToggle.set(null);
        this.errorMessage.set('No fue posible cambiar el estado del proveedor.');
      },
    });
  }

  protected initials(supplier: Supplier): string {
    return supplier.company_name
      .split(/\s+/)
      .slice(0, 2)
      .map((part) => part.charAt(0).toUpperCase())
      .join('');
  }

  private hasPermission(permission: (typeof PERMISSIONS)[keyof typeof PERMISSIONS]): boolean {
    return Boolean(this.user?.permissions?.includes(permission));
  }
}
