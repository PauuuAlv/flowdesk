import { Component, inject } from '@angular/core';
import { Meta, Title } from '@angular/platform-browser';
import { NavigationEnd, Router, RouterOutlet } from '@angular/router';
import { filter } from 'rxjs';

@Component({
  selector: 'app-root',
  imports: [RouterOutlet],
  templateUrl: './app.html',
  styleUrl: './app.scss',
})
export class App {
  private readonly router = inject(Router);
  private readonly title = inject(Title);
  private readonly meta = inject(Meta);

  constructor() {
    this.router.events
      .pipe(filter((event): event is NavigationEnd => event instanceof NavigationEnd))
      .subscribe((event) => {
        const path = event.urlAfterRedirects;
        const isPlatform = path.startsWith('/administracion-flowdesk');
        this.title.setTitle(this.pageTitle(path));
        this.meta.updateTag({
          name: 'robots',
          content: isPlatform ? 'noindex, nofollow, noarchive' : 'index, follow',
        });
      });
  }

  private pageTitle(path: string): string {
    const titles: Array<[string, string]> = [
      ['/administracion-flowdesk/iniciar-sesion', 'Acceso de administración | Flowdesk'],
      ['/administracion-flowdesk/empresas', 'Empresas | Administración de Flowdesk'],
      ['/administracion-flowdesk/planes', 'Planes | Administración de Flowdesk'],
      ['/administracion-flowdesk/suscripciones', 'Suscripciones | Administración de Flowdesk'],
      ['/administracion-flowdesk/equipo', 'Equipo | Administración de Flowdesk'],
      ['/administracion-flowdesk/auditoria', 'Auditoría | Administración de Flowdesk'],
      ['/administracion-flowdesk/perfil', 'Perfil | Administración de Flowdesk'],
      ['/administracion-flowdesk', 'Panel de plataforma | Flowdesk'],
      ['/panel/configuracion/etapas-oportunidad', 'Etapas de oportunidad | Flowdesk'],
      ['/panel/configuracion/unidades', 'Unidades de medida | Flowdesk'],
      ['/panel/configuracion/marcas', 'Marcas | Flowdesk'],
      ['/panel/configuracion/categorias', 'Categorías | Flowdesk'],
      ['/panel/configuracion/empresa', 'Configuración de empresa | Flowdesk'],
      ['/panel/configuracion/plan/resultado', 'Resultado del pago | Flowdesk'],
      ['/panel/configuracion/plan', 'Plan y uso | Flowdesk'],
      ['/panel/ordenes-compra', 'Órdenes de compra | Flowdesk'],
      ['/panel/cuentas-por-cobrar', 'Cuentas por cobrar | Flowdesk'],
      ['/panel/cuentas-por-pagar', 'Cuentas por pagar | Flowdesk'],
      ['/panel/clientes', 'Clientes | Flowdesk'],
      ['/panel/oportunidades', 'Oportunidades | Flowdesk'],
      ['/panel/actividades', 'Actividades | Flowdesk'],
      ['/panel/cotizaciones', 'Cotizaciones | Flowdesk'],
      ['/panel/proveedores', 'Proveedores | Flowdesk'],
      ['/panel/prospectos', 'Prospectos | Flowdesk'],
      ['/panel/contratos', 'Contratos | Flowdesk'],
      ['/panel/tickets', 'Tickets | Flowdesk'],
      ['/panel/inventario', 'Inventario | Flowdesk'],
      ['/panel/entregas', 'Entregas | Flowdesk'],
      ['/panel/utilidad', 'Rentabilidad | Flowdesk'],
      ['/panel/reportes', 'Reportes | Flowdesk'],
      ['/panel/productos', 'Productos | Flowdesk'],
      ['/panel/servicios', 'Servicios | Flowdesk'],
      ['/panel/usuarios', 'Integrantes | Flowdesk'],
      ['/panel/roles', 'Roles y permisos | Flowdesk'],
      ['/panel/auditoria', 'Auditoría | Flowdesk'],
      ['/panel/perfil', 'Perfil | Flowdesk'],
      ['/panel/sin-permiso', 'Acceso restringido | Flowdesk'],
      ['/panel', 'Panel | Flowdesk'],
      ['/accept-invite', 'Aceptar invitación | Flowdesk'],
      ['/olvide-mi-contrasena', 'Recuperar contraseña | Flowdesk'],
      ['/restablecer-contrasena', 'Restablecer contraseña | Flowdesk'],
      ['/reset-password', 'Restablecer contraseña | Flowdesk'],
      ['/iniciar-sesion', 'Iniciar sesión | Flowdesk'],
    ];
    return titles.find(([prefix]) => path.startsWith(prefix))?.[1] ?? 'Flowdesk';
  }
}
