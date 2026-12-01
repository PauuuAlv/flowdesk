import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { ActivityService } from './activity.service';
describe('ActivityService', () => {
  let service: ActivityService;
  let http: HttpTestingController;
  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    service = TestBed.inject(ActivityService);
    http = TestBed.inject(HttpTestingController);
  });
  afterEach(() => http.verify());
  it('lists activities', () => {
    service.list().subscribe();
    const request = http.expectOne('/api/activities?scope=mine');
    expect(request.request.method).toBe('GET');
    request.flush([]);
  });
  it('completes an activity', () => {
    service.updateStatus('1', 'completed').subscribe();
    const request = http.expectOne('/api/activities/1/status');
    expect(request.request.body).toEqual({ status: 'completed' });
    request.flush({});
  });
});
