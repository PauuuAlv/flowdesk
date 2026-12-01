import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { provideRouter } from '@angular/router';

import { authInterceptor } from './auth.interceptor';

describe('authInterceptor', () => {
  let http: HttpClient;
  let httpController: HttpTestingController;

  beforeEach(() => {
    localStorage.clear();
    TestBed.configureTestingModule({
      providers: [
        provideRouter([]),
        provideHttpClient(withInterceptors([authInterceptor])),
        provideHttpClientTesting(),
      ],
    });

    http = TestBed.inject(HttpClient);
    httpController = TestBed.inject(HttpTestingController);
  });

  afterEach(() => {
    httpController.verify();
    localStorage.clear();
  });

  it('should refresh an expired access token and retry the protected request', () => {
    let receivedRole = '';
    http.get<{ role: string }>('/api/auth/me').subscribe((response) => {
      receivedRole = response.role;
    });

    const firstRequest = httpController.expectOne('/api/auth/me');
    expect(firstRequest.request.headers.has('Authorization')).toBeFalse();
    firstRequest.flush({}, { status: 401, statusText: 'Unauthorized' });

    const refreshRequest = httpController.expectOne('/api/auth/refresh');
    expect(refreshRequest.request.headers.has('Authorization')).toBeFalse();
    expect(refreshRequest.request.body).toEqual({});
    refreshRequest.flush({
      access_token: 'new-access-token',
      refresh_token: 'valid-refresh-token',
      token_type: 'bearer',
    });

    const retriedRequest = httpController.expectOne('/api/auth/me');
    expect(retriedRequest.request.headers.has('Authorization')).toBeFalse();
    retriedRequest.flush({ role: 'admin' });

    expect(receivedRole).toBe('admin');
  });

  it('should rely on the HttpOnly cookie for platform administrator requests', () => {
    http.post('/api/platform-admin/tenants', {}).subscribe();

    const request = httpController.expectOne('/api/platform-admin/tenants');
    expect(request.request.headers.has('Authorization')).toBeFalse();
    request.flush({});
  });
});
