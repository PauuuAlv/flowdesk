import io
import logging
import uuid
from html import escape
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from fastapi import APIRouter,Depends,HTTPException,status
from fastapi.responses import StreamingResponse
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import Paragraph,Spacer,Table,TableStyle,SimpleDocTemplate
from sqlalchemy import func
from sqlalchemy.orm import Session
from app.core.currencies import tenant_currency
from app.core.database import get_db
from app.core.config import settings
from app.models.client import Client
from app.models.opportunity import Opportunity
from app.models.product import Product
from app.models.quote import Quote,QuoteItem
from app.models.tenant import Tenant
from app.models.user import User
from app.schemas.quote import QuoteItemResponse,QuoteResponse,SaveQuoteRequest,SendQuoteEmailRequest,UpdateQuoteStatusRequest,calculate_totals
from app.security.permissions import require_permission
from app.core.audit import record_event
from app.services.audit_report import resolve_timezone
from app.services.email import EmailAddress,EmailAttachment,EmailService,get_email_service
from app.services.quantities import ensure_quantity_allowed

router=APIRouter()
logger=logging.getLogger("flowdesk.quotes")


def _included_tax(amount:Decimal,tax_rate:Decimal)->Decimal:
    """Obtiene la parte de IVA cuando el importe ya incluye el impuesto."""
    money=Decimal("0.01")
    if amount<=0 or tax_rate<=0:return Decimal("0.00")
    return (amount*tax_rate/(Decimal("100")+tax_rate)).quantize(money,ROUND_HALF_UP)


def _get(quote_id:uuid.UUID,tenant_id,db:Session):
    item=db.query(Quote).filter(Quote.id==quote_id,Quote.tenant_id==tenant_id).first()
    if not item:raise HTTPException(404,"Quote not found")
    return item


def _relations(payload:SaveQuoteRequest,tenant_id,db:Session):
    try:client_id=uuid.UUID(payload.client_id);owner_id=uuid.UUID(payload.owner_user_id);opportunity_id=uuid.UUID(payload.opportunity_id) if payload.opportunity_id else None
    except ValueError as exc:raise HTTPException(422,"Invalid identifier") from exc
    client=db.query(Client).filter(Client.id==client_id,Client.tenant_id==tenant_id).first();owner=db.query(User).filter(User.id==owner_id,User.tenant_id==tenant_id,User.status=="active").first();opportunity=None
    if opportunity_id:opportunity=db.query(Opportunity).filter(Opportunity.id==opportunity_id,Opportunity.tenant_id==tenant_id).first()
    if not client:raise HTTPException(404,"Client not found")
    if not owner:raise HTTPException(404,"Owner not found")
    if opportunity_id and not opportunity:raise HTTPException(404,"Opportunity not found")
    if opportunity and opportunity.client_id!=client.id:raise HTTPException(409,"Opportunity does not belong to client")
    return client,owner,opportunity


def _effective_status(item:Quote):return "expired" if item.status=="sent" and item.valid_until<date.today() else item.status
def _folio(item:Quote)->str:return f"{item.prefix or 'COT'}-{item.issue_date.year}-{item.sequence:04d}"


def _versions(item:Quote)->dict:
    """Cotización de origen y nuevas versiones creadas a partir de esta."""
    from sqlalchemy.orm import object_session
    db=object_session(item);source=None;revisions=[]
    if db is not None:
        if item.source_quote_id:source=db.query(Quote).filter(Quote.id==item.source_quote_id).first()
        revisions=db.query(Quote).filter(Quote.source_quote_id==item.id).order_by(Quote.sequence).all()
    return {"source_quote_id":str(source.id) if source else None,"source_quote_folio":_folio(source) if source else None,
            "revisions":[{"id":str(x.id),"folio":_folio(x),"status":_effective_status(x)} for x in revisions]}


def _serialize(item:Quote,tenant:Tenant|None):
    tenant_name=tenant.name if tenant else "Empresa";prefix=item.prefix or "COT"
    return QuoteResponse(**_versions(item),id=str(item.id),folio=f"{prefix}-{item.issue_date.year}-{item.sequence:04d}",tenant_name=tenant_name,client_id=str(item.client_id),client_name=item.client.company_name,client_contact=item.client.contact_name,client_email=item.client.email,opportunity_id=str(item.opportunity_id) if item.opportunity_id else None,opportunity_name=item.opportunity.name if item.opportunity else None,owner_user_id=str(item.owner_user_id),owner_name=item.owner.full_name or item.owner.email,owner_email=item.owner.email,issue_date=item.issue_date,valid_until=item.valid_until,currency=item.currency,discount=item.discount,tax_rate=item.tax_rate,subtotal=item.subtotal,tax=item.tax,total=item.total,status=_effective_status(item),notes=item.notes,items=[QuoteItemResponse(id=str(x.id),product_id=str(x.product_id) if x.product_id else None,position=x.position,description=x.description,quantity=x.quantity,unit_price=x.unit_price,gross_amount=x.gross_amount,discount_percent=x.discount_percent,discount_amount=x.discount_amount,amount=x.amount) for x in item.items],created_at=item.created_at,updated_at=item.updated_at)

def _quote_items(payload:SaveQuoteRequest,tenant_id,db:Session,currency:str):
    items=[]
    for position,x in enumerate(payload.items,1):
        product_id=None
        if x.product_id:
            try:product_id=uuid.UUID(x.product_id)
            except ValueError as exc:raise HTTPException(422,"Invalid product identifier") from exc
            product=db.query(Product).filter(Product.id==product_id,Product.tenant_id==tenant_id).first()
            if not product:raise HTTPException(404,"Product not found")
            # Un concepto del catálogo debe estar en la misma moneda que la cotización.
            if product.currency!=currency:raise HTTPException(422,{"code":"PRODUCT_CURRENCY_MISMATCH","product":product.name,"product_currency":product.currency,"quote_currency":currency})
            # Pieza, licencia…: solo cantidades enteras (según su unidad de medida).
            ensure_quantity_allowed(product,x.quantity)
        gross=x.quantity*x.unit_price;discount=gross*x.discount_percent/100
        items.append(QuoteItem(product_id=product_id,position=position,description=x.description,quantity=x.quantity,unit_price=x.unit_price,gross_amount=gross,discount_percent=x.discount_percent,discount_amount=discount,amount=gross-discount))
    return items

def _tenant(tenant_id,db:Session):return db.query(Tenant).filter(Tenant.id==tenant_id).first()


@router.get("",response_model=list[QuoteResponse])
def list_quotes(db:Session=Depends(get_db),user:User=Depends(require_permission("quotes.view"))):
    tenant=_tenant(user.tenant_id,db);return [_serialize(x,tenant) for x in db.query(Quote).filter(Quote.tenant_id==user.tenant_id).order_by(Quote.created_at.desc()).all()]


@router.post("",response_model=QuoteResponse,status_code=status.HTTP_201_CREATED)
def create_quote(payload:SaveQuoteRequest,db:Session=Depends(get_db),user:User=Depends(require_permission("quotes.create"))):
    client,owner,opportunity=_relations(payload,user.tenant_id,db);subtotal,discount,total=calculate_totals(payload);sequence=(db.query(func.max(Quote.sequence)).filter(Quote.tenant_id==user.tenant_id).scalar() or 0)+1;tenant=_tenant(user.tenant_id,db)
    item=Quote(tenant_id=user.tenant_id,sequence=sequence,prefix=tenant.quote_prefix if tenant else "COT",client_id=client.id,owner_user_id=owner.id,opportunity_id=opportunity.id if opportunity else None,issue_date=payload.issue_date,valid_until=payload.valid_until,currency=payload.currency or tenant_currency(db,user.tenant_id),discount=discount,tax_rate=0,subtotal=subtotal,tax=0,total=total,notes=payload.notes,status="draft")
    item.items=_quote_items(payload,user.tenant_id,db,item.currency);db.add(item);db.commit();db.refresh(item);return _serialize(item,tenant)


@router.get("/{quote_id}",response_model=QuoteResponse)
def get_quote(quote_id:uuid.UUID,db:Session=Depends(get_db),user:User=Depends(require_permission("quotes.view"))):return _serialize(_get(quote_id,user.tenant_id,db),_tenant(user.tenant_id,db))

# Zona horaria por defecto para la hora de emisión (si el navegador no envía la suya).
DEFAULT_TIMEZONE="America/Mexico_City"


def _zone(tz:str|None):
    return resolve_timezone(tz or DEFAULT_TIMEZONE)


def _render_pdf(data:QuoteResponse,tenant:Tenant|None,*,show_status:bool=True,tz=None)->io.BytesIO:
    """PDF de la cotización con la identidad de la EMPRESA que cotiza (logo,
    nombre y datos de contacto), no la de Flowdesk.

    - show_status: el recuadro de estado (Borrador, Enviada…) es información
      interna; se muestra en la descarga del sistema pero no en el PDF que
      se envía al cliente.
    - tz: zona horaria para la hora de emisión."""
    issued_at=f"{data.issue_date.strftime('%d/%m/%Y')} {data.created_at.astimezone(tz or _zone(None)).strftime('%H:%M')} h"
    buffer=io.BytesIO()
    navy=colors.HexColor("#123040")
    blue=colors.HexColor("#275d78")
    gold=colors.HexColor("#d78d36")
    ink=colors.HexColor("#132735")
    muted=colors.HexColor("#5f6b76")
    line=colors.HexColor("#dfe4e8")
    soft=colors.HexColor("#f3f6f8")
    white=colors.white
    styles=getSampleStyleSheet()
    body=ParagraphStyle("QuoteBody",parent=styles["BodyText"],fontName="Helvetica",fontSize=9.5,leading=14,textColor=ink)
    small=ParagraphStyle("QuoteSmall",parent=body,fontSize=8,leading=11,textColor=muted)
    label=ParagraphStyle("QuoteLabel",parent=small,fontName="Helvetica-Bold",fontSize=7.5,leading=10,textColor=blue,spaceAfter=3)
    table_header=ParagraphStyle("QuoteTableHeader",parent=label,textColor=white)
    title=ParagraphStyle("QuoteTitle",parent=styles["Heading1"],fontName="Helvetica-Bold",fontSize=22,leading=26,textColor=navy,spaceAfter=4)
    right=ParagraphStyle("QuoteRight",parent=body,alignment=TA_RIGHT)
    total_style=ParagraphStyle("QuoteTotal",parent=right,fontName="Helvetica-Bold",fontSize=13,leading=16,textColor=white)
    doc=SimpleDocTemplate(buffer,pagesize=letter,rightMargin=1.5*cm,leftMargin=1.5*cm,topMargin=3.0*cm,bottomMargin=1.7*cm)

    def decorate_page(canvas,document):
        width,height=letter
        canvas.saveState()
        canvas.setFillColor(navy)
        canvas.rect(0,height-2.15*cm,width,2.15*cm,fill=1,stroke=0)
        logo_path=Path(settings.MEDIA_ROOT)/"logos"/f"{tenant.id}.webp" if tenant else None
        name_x=1.5*cm
        if logo_path and logo_path.exists():
            logo=ImageReader(str(logo_path));source_width,source_height=logo.getSize();max_width,max_height=3.8*cm,1.35*cm
            scale=min(max_width/source_width,max_height/source_height);logo_width,logo_height=source_width*scale,source_height*scale
            logo_x=1.5*cm;logo_y=height-1.75*cm+(max_height-logo_height)/2
            canvas.setFillColor(white);canvas.roundRect(logo_x,logo_y,logo_width,logo_height,.12*cm,fill=1,stroke=0)
            canvas.drawImage(logo,logo_x,logo_y,width=logo_width,height=logo_height,mask="auto")
            name_x=logo_x+logo_width+.45*cm
        # Nombre de la empresa (y razón social / RFC debajo, si existen).
        company_name=(tenant.name if tenant else data.tenant_name) or "Empresa"
        legal=" · ".join(x for x in [(tenant.legal_name if tenant else None),(f"RFC {tenant.tax_id}" if tenant and tenant.tax_id else None)] if x)
        canvas.setFillColor(white);canvas.setFont("Helvetica-Bold",15 if legal else 16)
        canvas.drawString(name_x,height-(1.05 if legal else 1.25)*cm,company_name[:48])
        if legal:
            canvas.setFillColor(colors.HexColor("#a9c9d8"));canvas.setFont("Helvetica",7.5)
            canvas.drawString(name_x,height-1.5*cm,legal[:80])
        # Datos de contacto de la empresa a la derecha.
        contact=[x for x in [(tenant.contact_email if tenant else None),(tenant.contact_phone if tenant else None),(tenant.website if tenant else None)] if x]
        canvas.setFillColor(colors.HexColor("#a9c9d8"));canvas.setFont("Helvetica",7.5)
        for index,value in enumerate(contact[:3]):
            canvas.drawRightString(width-1.5*cm,height-(0.8+index*0.38)*cm,value[:60])
        canvas.setStrokeColor(line)
        canvas.line(1.5*cm,1.25*cm,width-1.5*cm,1.25*cm)
        canvas.setFillColor(muted)
        canvas.setFont("Helvetica",7.5)
        canvas.drawRightString(width-1.5*cm,.75*cm,f"Página {document.page}")
        canvas.restoreState()

    status_labels={"draft":"BORRADOR","sent":"ENVIADA","accepted":"ACEPTADA","rejected":"RECHAZADA","expired":"VENCIDA"}
    heading_title=Paragraph(f"Cotización <font color='#275d78'>{data.folio}</font>",title)
    heading=Table([
        [heading_title,Paragraph(f"<b>{status_labels.get(data.status,data.status.upper())}</b>",right)],
        [Paragraph(data.tenant_name,body),""]
    ],colWidths=[12.5*cm,5.0*cm])
    heading.setStyle(TableStyle([("VALIGN",(0,0),(-1,-1),"TOP"),("BACKGROUND",(1,0),(1,0),soft),("BOX",(1,0),(1,0),.5,line),("LEFTPADDING",(1,0),(1,0),10),("RIGHTPADDING",(1,0),(1,0),10),("TOPPADDING",(1,0),(1,0),7),("BOTTOMPADDING",(1,0),(1,0),7)]))
    if not show_status:
        heading=Table([[heading_title],[Paragraph(data.tenant_name,body)]],colWidths=[17.5*cm])
        heading.setStyle(TableStyle([("VALIGN",(0,0),(-1,-1),"TOP")]))

    client_card=Table([
        [Paragraph("PREPARADA PARA",label),Paragraph("VIGENCIA Y RESPONSABLE",label)],
        [Paragraph(f"<b>{data.client_name}</b><br/>{data.client_contact or 'Sin contacto registrado'}<br/><font color='#5f6b76'>{data.client_email or 'Sin correo registrado'}</font>",body),Paragraph(f"Emisión: <b>{issued_at}</b><br/>Válida hasta: <b>{data.valid_until.strftime('%d/%m/%Y')}</b><br/>Responsable: <b>{data.owner_name}</b>",body)]
    ],colWidths=[9.0*cm,8.5*cm])
    client_card.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,-1),soft),("BOX",(0,0),(-1,-1),.6,line),("LINEBEFORE",(1,0),(1,-1),.6,line),("VALIGN",(0,0),(-1,-1),"TOP"),("LEFTPADDING",(0,0),(-1,-1),12),("RIGHTPADDING",(0,0),(-1,-1),12),("TOPPADDING",(0,0),(-1,0),10),("BOTTOMPADDING",(0,0),(-1,0),2),("TOPPADDING",(0,1),(-1,1),2),("BOTTOMPADDING",(0,1),(-1,1),11)]))

    rows=[[Paragraph("DESCRIPCIÓN",table_header),Paragraph("CANT.",table_header),Paragraph(f"PRECIO ({data.currency})",table_header),Paragraph("DESC.",table_header),Paragraph(f"IMPORTE ({data.currency})",table_header)]]
    rows += [[Paragraph(x.description,body),f"{x.quantity:,.2f}",f"${x.unit_price:,.2f}",f"{x.discount_percent:,.2f}%",f"${x.amount:,.2f}"] for x in data.items]
    items_table=Table(rows,colWidths=[7.0*cm,1.8*cm,3.0*cm,2.2*cm,3.5*cm],repeatRows=1)
    item_style=[("BACKGROUND",(0,0),(-1,0),navy),("TEXTCOLOR",(0,0),(-1,0),white),("VALIGN",(0,0),(-1,-1),"MIDDLE"),("ALIGN",(1,1),(-1,-1),"RIGHT"),("GRID",(0,0),(-1,-1),.35,line),("LEFTPADDING",(0,0),(-1,-1),9),("RIGHTPADDING",(0,0),(-1,-1),9),("TOPPADDING",(0,0),(-1,-1),8),("BOTTOMPADDING",(0,0),(-1,-1),8)]
    for row_index in range(2,len(rows),2):item_style.append(("BACKGROUND",(0,row_index),(-1,row_index),colors.HexColor("#f8fafb")))
    items_table.setStyle(TableStyle(item_style))

    total_rows=[
        [Paragraph("Subtotal",body),Paragraph(f"${data.subtotal:,.2f} {data.currency}",right)],
        [Paragraph("Descuento",body),Paragraph(f"-${data.discount:,.2f} {data.currency}",right)],
    ]
    # Las cotizaciones actuales capturan precios con IVA incluido. Para registros
    # históricos no volvemos a sumar el impuesto: solo mostramos cuánto IVA ya
    # está contenido en el importe final.
    display_total=(data.subtotal-data.discount).quantize(Decimal("0.01"),ROUND_HALF_UP)
    historical_tax=_included_tax(display_total,data.tax_rate) if data.tax else Decimal("0.00")
    if historical_tax: total_rows.append([Paragraph(f"IVA incluido ({data.tax_rate:,.2f}%)",body),Paragraph(f"${historical_tax:,.2f} {data.currency}",right)])
    total_rows.append([Paragraph("TOTAL",total_style),Paragraph(f"${display_total:,.2f} {data.currency}",total_style)])
    totals=Table(total_rows,colWidths=[3.8*cm,4.7*cm])
    total_index=len(total_rows)-1
    totals.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,total_index-1),soft),("BACKGROUND",(0,total_index),(-1,total_index),blue),("BOX",(0,0),(-1,-1),.6,line),("LINEABOVE",(0,total_index),(-1,total_index),1,gold),("LEFTPADDING",(0,0),(-1,-1),11),("RIGHTPADDING",(0,0),(-1,-1),11),("TOPPADDING",(0,0),(-1,-1),7),("BOTTOMPADDING",(0,0),(-1,-1),7)]))
    totals_wrapper=Table([["",totals]],colWidths=[9.0*cm,8.5*cm])
    totals_wrapper.setStyle(TableStyle([("VALIGN",(0,0),(-1,-1),"TOP"),("LEFTPADDING",(0,0),(-1,-1),0),("RIGHTPADDING",(0,0),(-1,-1),0)]))

    story=[heading,Spacer(1,14),client_card,Spacer(1,18),items_table,Spacer(1,14),totals_wrapper]
    if data.notes:
        notes=Table([[Paragraph("NOTAS",label)],[Paragraph(data.notes,body)]],colWidths=[17.5*cm])
        notes.setStyle(TableStyle([("BACKGROUND",(0,0),(-1,-1),colors.HexColor("#fff8ef")),("BOX",(0,0),(-1,-1),.6,colors.HexColor("#efd1a8")),("LEFTPADDING",(0,0),(-1,-1),11),("RIGHTPADDING",(0,0),(-1,-1),11),("TOPPADDING",(0,0),(-1,-1),7),("BOTTOMPADDING",(0,0),(-1,-1),7)]))
        story.extend([Spacer(1,16),notes])
    doc.build(story,onFirstPage=decorate_page,onLaterPages=decorate_page)
    buffer.seek(0)
    return buffer


@router.get("/{quote_id}/pdf")
def quote_pdf(quote_id:uuid.UUID,tz:str|None=None,db:Session=Depends(get_db),user:User=Depends(require_permission("quotes.view"))):
    """Descarga desde el sistema: incluye el recuadro de estado."""
    tenant=_tenant(user.tenant_id,db);data=_serialize(_get(quote_id,user.tenant_id,db),tenant)
    return StreamingResponse(_render_pdf(data,tenant,tz=_zone(tz)),media_type="application/pdf",headers={"Content-Disposition":f'attachment; filename="{data.folio}.pdf"'})


@router.patch("/{quote_id}",response_model=QuoteResponse)
def update_quote(quote_id:uuid.UUID,payload:SaveQuoteRequest,db:Session=Depends(get_db),user:User=Depends(require_permission("quotes.update"))):
    item=_get(quote_id,user.tenant_id,db)
    if item.status!="draft":raise HTTPException(409,"Only draft quotes can be edited")
    client,owner,opportunity=_relations(payload,user.tenant_id,db);subtotal,discount,total=calculate_totals(payload)
    for key,value in {"client_id":client.id,"owner_user_id":owner.id,"opportunity_id":opportunity.id if opportunity else None,"issue_date":payload.issue_date,"valid_until":payload.valid_until,"discount":discount,"tax_rate":0,"subtotal":subtotal,"tax":0,"total":total,"notes":payload.notes}.items():setattr(item,key,value)
    if payload.currency:item.currency=payload.currency
    item.items=_quote_items(payload,user.tenant_id,db,item.currency);db.commit();db.refresh(item);return _serialize(item,_tenant(user.tenant_id,db))


@router.patch("/{quote_id}/status",response_model=QuoteResponse)
def update_status(quote_id:uuid.UUID,payload:UpdateQuoteStatusRequest,db:Session=Depends(get_db),user:User=Depends(require_permission("quotes.status"))):
    item=_get(quote_id,user.tenant_id,db);allowed={"draft":{"sent"},"sent":{"accepted","rejected"}}
    if payload.status not in allowed.get(item.status,set()):raise HTTPException(409,"Invalid quote status transition")
    item.status=payload.status;db.commit();db.refresh(item);return _serialize(item,_tenant(user.tenant_id,db))


# Estados desde los que se puede rehacer la cotización como una nueva.
REVISABLE_STATUSES={"rejected","expired"}


@router.post("/{quote_id}/revise",response_model=QuoteResponse,status_code=status.HTTP_201_CREATED)
def revise_quote(quote_id:uuid.UUID,db:Session=Depends(get_db),user:User=Depends(require_permission("quotes.create"))):
    """Crea una cotización nueva (borrador, folio propio) a partir de una
    rechazada o vencida: mismo cliente, oportunidad, responsable, moneda, notas
    y partidas, con fecha de hoy y la vigencia configurada de la empresa. La
    original no cambia y ambas quedan ligadas."""
    source=_get(quote_id,user.tenant_id,db)
    if _effective_status(source) not in REVISABLE_STATUSES:
        raise HTTPException(409,{"code":"QUOTE_NOT_REVISABLE","message":"Solo se crea una nueva cotización a partir de una rechazada o vencida."})
    tenant=_tenant(user.tenant_id,db);today=date.today()
    owner=source.owner if source.owner and source.owner.status=="active" else user
    sequence=(db.query(func.max(Quote.sequence)).filter(Quote.tenant_id==user.tenant_id).scalar() or 0)+1
    item=Quote(tenant_id=user.tenant_id,sequence=sequence,prefix=(tenant.quote_prefix if tenant else None) or source.prefix or "COT",
        client_id=source.client_id,owner_user_id=owner.id,opportunity_id=source.opportunity_id,issue_date=today,
        valid_until=today+timedelta(days=(tenant.quote_validity_days if tenant else None) or 15),currency=source.currency,
        discount=source.discount,tax_rate=source.tax_rate,subtotal=source.subtotal,tax=source.tax,total=source.total,
        notes=source.notes,status="draft",source_quote_id=source.id)
    item.items=[QuoteItem(product_id=x.product_id,position=x.position,description=x.description,quantity=x.quantity,
        unit_price=x.unit_price,gross_amount=x.gross_amount,discount_percent=x.discount_percent,discount_amount=x.discount_amount,
        amount=x.amount,cost_override=x.cost_override) for x in source.items]
    db.add(item);db.flush()
    record_event(db,"quote.revised",f"Creó la cotización {_folio(item)} a partir de la {_folio(source)} ({_effective_status(source)=='rejected' and 'rechazada' or 'vencida'})",
        tenant_id=user.tenant_id,entity="quotes",entity_id=item.id,details={"source":_folio(source)})
    db.commit();db.refresh(item);return _serialize(item,tenant)


def _money(value,currency:str)->str:
    return f"${value:,.2f} {currency}"


@router.post("/{quote_id}/send",response_model=QuoteResponse)
def send_quote_email(
    quote_id:uuid.UUID,
    payload:SendQuoteEmailRequest,
    db:Session=Depends(get_db),
    user:User=Depends(require_permission("quotes.status")),
    email_service:EmailService=Depends(get_email_service),
):
    """Envía la cotización (PDF adjunto) al cliente por correo.

    - Remitente: el responsable de la cotización (nombre y correo); las
      respuestas del cliente le llegan a él (Reply-To).
    - Destinatario: el contacto y correo del cliente.
    - Un borrador pasa a "enviada" solo si el correo se envió bien.
    """
    item=_get(quote_id,user.tenant_id,db)
    if item.status not in ("draft","sent"):raise HTTPException(409,"Only draft or sent quotes can be emailed")
    tenant=_tenant(user.tenant_id,db);data=_serialize(item,tenant)
    if not data.client_email:raise HTTPException(422,"Client has no email")
    owner=item.owner
    sender=EmailAddress(email=owner.email,name=owner.full_name or None)
    recipient=EmailAddress(email=data.client_email,name=data.client_contact or data.client_name)
    company=data.tenant_name
    greeting=f"Hola {data.client_contact}," if data.client_contact else "Hola,"
    summary=(f"Te compartimos la cotización {data.folio} de {company} por un total de "
             f"{_money(data.total,data.currency)}, vigente hasta el {data.valid_until.strftime('%d/%m/%Y')}.")
    message=(payload.message or "").strip()
    signature=[owner.full_name or owner.email,company,owner.email]
    text="\n\n".join(x for x in [greeting,summary,message,"Encontrarás el detalle en el PDF adjunto.","Saludos,\n"+"\n".join(signature)] if x)
    html=(f"<p>{escape(greeting)}</p><p>{escape(summary)}</p>"
          +(f"<p>{escape(message).replace(chr(10),'<br/>')}</p>" if message else "")
          +"<p>Encontrarás el detalle en el PDF adjunto.</p>"
          +"<p>Saludos,<br/>"+"<br/>".join(escape(x) for x in signature)+"</p>")
    # Al cliente se le envía sin el recuadro de estado (es información interna).
    pdf=_render_pdf(data,tenant,show_status=False,tz=_zone(payload.tz)).getvalue()
    try:
        email_service.send_quote(
            sender=sender,recipient=recipient,subject=f"Cotización {data.folio} - {company}",
            text=text,html=html,attachment=EmailAttachment(filename=f"{data.folio}.pdf",content=pdf),
        )
    except Exception as exc:
        logger.exception("Quote email delivery failed quote=%s",item.id)
        raise HTTPException(502,"Email delivery failed") from exc

    was_draft=item.status=="draft"
    if was_draft:item.status="sent"
    record_event(
        db,"quote.email_sent",f"Envió por correo la cotización {data.folio} a {data.client_email}",
        tenant_id=user.tenant_id,entity="quotes",entity_id=item.id,
        details={"folio":data.folio,"from":sender.formatted(),"to":recipient.formatted(),"marked_sent":was_draft},
    )
    db.commit();db.refresh(item)
    return _serialize(item,tenant)
