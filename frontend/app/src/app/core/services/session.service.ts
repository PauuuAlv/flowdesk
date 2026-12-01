import { inject, Injectable } from '@angular/core';
import { Subject } from 'rxjs';

import { UserMeResponse } from '../models/auth.models';
import { KnownAccountsService } from './known-accounts.service';

@Injectable({ providedIn: 'root' })
export class SessionService {
  private readonly knownAccounts = inject(KnownAccountsService);
  private readonly userUpdates = new Subject<UserMeResponse | null>();
  readonly userUpdates$ = this.userUpdates.asObservable();
  private readonly userKey = 'flowdesk.user';
  private readonly platformAdminEmailKey = 'flowdesk.platform_admin.email';

  saveUser(user: UserMeResponse): void {
    localStorage.setItem(this.userKey, JSON.stringify(user));
    // Se recuerda en el selector de cuentas de este navegador.
    this.knownAccounts.remember(user);
    this.userUpdates.next(user);
  }

  getUser(): UserMeResponse | null {
    const storedUser = localStorage.getItem(this.userKey);
    if (!storedUser) return null;

    try {
      return JSON.parse(storedUser) as UserMeResponse;
    } catch {
      localStorage.removeItem(this.userKey);
      return null;
    }
  }

  savePlatformAdminEmail(email: string): void {
    localStorage.setItem(this.platformAdminEmailKey, email);
  }

  getPlatformAdminEmail(): string | null {
    return localStorage.getItem(this.platformAdminEmailKey);
  }

  clearPlatformAdmin(): void {
    localStorage.removeItem(this.platformAdminEmailKey);
  }

  clear(): void {
    localStorage.removeItem(this.userKey);
    this.userUpdates.next(null);
  }
}
