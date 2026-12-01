import { HttpErrorResponse, HttpInterceptorFn } from '@angular/common/http';
import { inject } from '@angular/core';
import { Router } from '@angular/router';
import { catchError, finalize, Observable, shareReplay, switchMap, throwError } from 'rxjs';

import { TokenResponse } from '../models/auth.models';
import { AuthService } from '../services/auth.service';
import { SessionService } from '../services/session.service';

let refreshRequest$: Observable<TokenResponse> | null = null;

const publicUserEndpoints = [
  '/api/auth/login',
  '/api/auth/register',
  '/api/auth/refresh',
  '/api/auth/forgot-password',
  '/api/auth/reset-password',
];

export const authInterceptor: HttpInterceptorFn = (request, next) => {
  const sessionService = inject(SessionService);
  const authService = inject(AuthService);
  const router = inject(Router);
  const isPlatformAdminRequest = request.url.startsWith('/api/platform-admin/');
  const isPlatformAdminLogin = request.url.startsWith('/api/platform-admin/auth/login');
  const isPublicUserRequest = publicUserEndpoints.some((url) => request.url.startsWith(url));
  const isProtectedUserRequest =
    request.url.startsWith('/api/') && !isPlatformAdminRequest && !isPublicUserRequest;

  if (isPlatformAdminRequest && !isPlatformAdminLogin) {
    return next(request).pipe(
      catchError((error: HttpErrorResponse) => {
        if (error.status === 401) {
          sessionService.clearPlatformAdmin();
          void router.navigate(['/administracion-flowdesk/iniciar-sesion'], {
            queryParams: {
              returnUrl: router.url,
              sesion: 'expirada',
            },
          });
        }
        return throwError(() => error);
      }),
    );
  }

  if (!isProtectedUserRequest) {
    return next(request);
  }

  return next(request).pipe(
    catchError((error: HttpErrorResponse) => {
      if (error.status !== 401) return throwError(() => error);

      if (!refreshRequest$) {
        refreshRequest$ = authService.refresh().pipe(
          catchError((refreshError) => {
            sessionService.clear();
            void router.navigate(['/iniciar-sesion'], {
              queryParams: { sesion: 'expirada' },
            });
            return throwError(() => refreshError);
          }),
          finalize(() => (refreshRequest$ = null)),
          shareReplay(1),
        );
      }

      return refreshRequest$.pipe(switchMap(() => next(request)));
    }),
  );
};
