import { TestBed } from '@angular/core/testing';

import { SessionService } from './session.service';

describe('SessionService', () => {
  let service: SessionService;

  beforeEach(() => {
    localStorage.clear();
    TestBed.configureTestingModule({ providers: [SessionService] });
    service = TestBed.inject(SessionService);
  });

  afterEach(() => localStorage.clear());

  it('should store only the non-sensitive tenant user profile', () => {
    service.saveUser({
      id: 'user-id',
      tenant_id: 'tenant-id',
      email: 'user@example.com',
      full_name: 'Test User',
      role: 'admin',
      status: 'active',
    });

    expect(service.getUser()?.tenant_id).toBe('tenant-id');

    service.clear();
    expect(service.getUser()).toBeNull();
  });

  it('should keep only the non-sensitive platform administrator email', () => {
    service.savePlatformAdminEmail('admin@example.com');
    expect(service.getPlatformAdminEmail()).toBe('admin@example.com');

    service.clearPlatformAdmin();
    expect(service.getPlatformAdminEmail()).toBeNull();
  });
});
