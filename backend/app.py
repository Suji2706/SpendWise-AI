import os, re, json, calendar
from datetime import date, datetime, timedelta
from decimal import Decimal
from functools import wraps
from pathlib import Path
from flask import Flask, request, jsonify
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy
from flask_jwt_extended import JWTManager, create_access_token, jwt_required, get_jwt_identity
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent/'.env')
db = SQLAlchemy()

class User(db.Model):
    id=db.Column(db.Integer, primary_key=True); name=db.Column(db.String(100), nullable=False); email=db.Column(db.String(180), unique=True, nullable=False, index=True); password=db.Column(db.String(255), nullable=False); currency=db.Column(db.String(8), default='INR'); created_at=db.Column(db.DateTime, default=datetime.utcnow)
class Subscription(db.Model):
    id=db.Column(db.Integer, primary_key=True); user_id=db.Column(db.Integer, db.ForeignKey('user.id'), index=True, nullable=False); name=db.Column(db.String(140), nullable=False); category=db.Column(db.String(60), default='Other'); amount=db.Column(db.Float, nullable=False); currency=db.Column(db.String(8), default='INR'); frequency=db.Column(db.String(20), default='Monthly'); start_date=db.Column(db.Date, default=date.today); renewal_date=db.Column(db.Date, nullable=False); payment_method=db.Column(db.String(80)); status=db.Column(db.String(24), default='Active'); notes=db.Column(db.Text); created_at=db.Column(db.DateTime, default=datetime.utcnow)
class UploadedBill(db.Model):
    id=db.Column(db.Integer, primary_key=True); user_id=db.Column(db.Integer, db.ForeignKey('user.id'), index=True, nullable=False); filename=db.Column(db.String(255)); extracted_json=db.Column(db.Text); status=db.Column(db.String(30), default='Needs review'); created_at=db.Column(db.DateTime, default=datetime.utcnow)
class Notification(db.Model):
    id=db.Column(db.Integer, primary_key=True); user_id=db.Column(db.Integer, db.ForeignKey('user.id'), index=True, nullable=False); title=db.Column(db.String(160)); message=db.Column(db.Text); due_date=db.Column(db.Date); read=db.Column(db.Boolean, default=False); created_at=db.Column(db.DateTime, default=datetime.utcnow)
class ApprovalRequest(db.Model):
    id=db.Column(db.Integer, primary_key=True); user_id=db.Column(db.Integer, db.ForeignKey('user.id'), index=True, nullable=False); action=db.Column(db.String(80)); description=db.Column(db.Text); status=db.Column(db.String(20), default='Pending'); decided_at=db.Column(db.DateTime)
class AuditLog(db.Model):
    id=db.Column(db.Integer, primary_key=True); user_id=db.Column(db.Integer, db.ForeignKey('user.id'), index=True, nullable=False); action=db.Column(db.String(80)); description=db.Column(db.Text); status=db.Column(db.String(30), default='Completed'); created_at=db.Column(db.DateTime, default=datetime.utcnow)
class ChatHistory(db.Model):
    id=db.Column(db.Integer, primary_key=True); user_id=db.Column(db.Integer, db.ForeignKey('user.id'), index=True, nullable=False); role=db.Column(db.String(20)); message=db.Column(db.Text); created_at=db.Column(db.DateTime, default=datetime.utcnow)
class DuplicateReview(db.Model):
    id=db.Column(db.Integer, primary_key=True); user_id=db.Column(db.Integer, db.ForeignKey('user.id'), index=True, nullable=False); subscription_id=db.Column(db.Integer, db.ForeignKey('subscription.id')); matched_id=db.Column(db.Integer, db.ForeignKey('subscription.id')); reason=db.Column(db.Text); status=db.Column(db.String(20), default='Open')

def log(uid, action, desc, status='Completed'):
    db.session.add(AuditLog(user_id=uid, action=action, description=desc, status=status))
def ser(s):
    return {'id':s.id,'name':s.name,'category':s.category,'amount':s.amount,'currency':s.currency,'frequency':s.frequency,'startDate':s.start_date.isoformat(),'renewalDate':s.renewal_date.isoformat(),'paymentMethod':s.payment_method or '', 'status':s.status,'notes':s.notes or ''}
def monthly(s): return s.amount * (12 if s.frequency.lower() in ('yearly','annual') else 52 if s.frequency.lower()=='weekly' else 1)
def user_subs(uid): return Subscription.query.filter_by(user_id=uid).all()
def advance(d, freq):
    if freq.lower() in ('yearly','annual'):
        y=d.year+1
        return date(y,d.month,min(d.day,calendar.monthrange(y,d.month)[1]))
    if freq.lower()=='weekly': return d+timedelta(days=7)
    m=d.month+(3 if freq.lower()=='quarterly' else 1); y=d.year+(m-1)//12; m=(m-1)%12+1
    return date(y,m,min(d.day,calendar.monthrange(y,m)[1]))
def generate_reminders(uidv):
    today=date.today()
    for sub in [s for s in user_subs(uidv) if s.status.lower() in ('active','free trial')]:
        days=(sub.renewal_date-today).days
        if days in (1,3,7,30,0) or days < 0:
            title=f"{'Overdue' if days < 0 else 'Due today' if days == 0 else f'{days}-day'} reminder: {sub.name}"
            if not Notification.query.filter_by(user_id=uidv,title=title,due_date=sub.renewal_date).first():
                db.session.add(Notification(user_id=uidv,title=title,message=f"{sub.name} renews {'today' if days == 0 else 'in '+str(days)+' days' if days > 0 else str(abs(days))+' days ago'} for {sub.currency} {sub.amount:,.2f}.",due_date=sub.renewal_date))
                log(uidv,'Renewal reminder generated',title)
    db.session.commit()
def scheduled_reminders():
    with app.app_context():
        for user in User.query.with_entities(User.id).all(): generate_reminders(user.id)
def app_factory():
    app=Flask(__name__); app.config['SQLALCHEMY_DATABASE_URI']=os.getenv('DATABASE_URL','sqlite:///spendwise.db'); app.config['SQLALCHEMY_TRACK_MODIFICATIONS']=False; app.config['JWT_SECRET_KEY']=os.getenv('JWT_SECRET_KEY','local-demo-secret-change-before-deploy-123456'); app.config['SECRET_KEY']=os.getenv('SECRET_KEY','local-demo-secret-change-before-deploy-123456'); app.config['MAX_CONTENT_LENGTH']=10*1024*1024; app.config['UPLOAD_FOLDER']=str(Path(__file__).parent/'uploads')
    allowed_origins=[origin.strip() for origin in os.getenv('FRONTEND_ORIGIN','http://localhost:5173,http://127.0.0.1:5173').split(',') if origin.strip()]
    CORS(app, origins=allowed_origins); db.init_app(app); JWTManager(app); Path(app.config['UPLOAD_FOLDER']).mkdir(exist_ok=True)
    with app.app_context(): db.create_all()
    def uid(): return int(get_jwt_identity())
    @app.get('/api/health')
    def health(): return jsonify(ok=True,service='SpendWise AI')
    @app.post('/api/auth/register')
    def register():
        d=request.get_json() or {}; name=(d.get('name') or '').strip(); email=(d.get('email') or '').lower().strip(); pw=d.get('password') or ''
        if not name or '@' not in email or len(pw)<8: return jsonify(error='Enter a name, valid email, and password with at least 8 characters.'),400
        if User.query.filter_by(email=email).first(): return jsonify(error='An account with this email already exists.'),409
        u=User(name=name,email=email,password=generate_password_hash(pw)); db.session.add(u); db.session.commit(); return jsonify(token=create_access_token(identity=str(u.id)),user={'name':u.name,'email':u.email})
    @app.post('/api/auth/login')
    def login():
        d=request.get_json() or {}; u=User.query.filter_by(email=(d.get('email') or '').lower().strip()).first()
        if not u or not check_password_hash(u.password,d.get('password') or ''): return jsonify(error='Email or password is incorrect.'),401
        return jsonify(token=create_access_token(identity=str(u.id)),user={'name':u.name,'email':u.email,'currency':u.currency})
    @app.get('/api/auth/me')
    @jwt_required()
    def me():
        u=db.session.get(User,uid()); return jsonify(user={'name':u.name,'email':u.email,'currency':u.currency})
    @app.route('/api/subscriptions',methods=['GET','POST'])
    @jwt_required()
    def subscriptions():
        if request.method=='GET': return jsonify(items=[ser(s) for s in user_subs(uid())])
        d=request.get_json() or {}
        try: amt=float(d.get('amount')); start=date.fromisoformat(d.get('startDate') or date.today().isoformat()); renewal=date.fromisoformat(d['renewalDate']) if d.get('renewalDate') else advance(start,d.get('frequency','Monthly'))
        except Exception: return jsonify(error='Enter a valid amount and date.'),400
        if amt<0 or not d.get('name'): return jsonify(error='Service name and a non-negative amount are required.'),400
        s=Subscription(user_id=uid(),name=d['name'].strip(),category=d.get('category','Other'),amount=amt,currency=d.get('currency','INR'),frequency=d.get('frequency','Monthly'),start_date=start,renewal_date=renewal,payment_method=d.get('paymentMethod'),status=d.get('status','Active'),notes=d.get('notes'))
        db.session.add(s); db.session.flush(); log(uid(),'Subscription created',f'Added {s.name}'); db.session.commit(); find_duplicates(uid()); return jsonify(item=ser(s)),201
    @app.route('/api/subscriptions/<int:sid>',methods=['PUT','DELETE'])
    @jwt_required()
    def subscription(sid):
        s=Subscription.query.filter_by(id=sid,user_id=uid()).first_or_404()
        if request.method=='DELETE': log(uid(),'Subscription deleted',f'Removed {s.name}'); db.session.delete(s); db.session.commit(); return jsonify(ok=True)
        d=request.get_json() or {}
        for key,col in [('name','name'),('category','category'),('currency','currency'),('frequency','frequency'),('paymentMethod','payment_method'),('status','status'),('notes','notes')]:
            if key in d: setattr(s,col,d[key])
        if 'amount' in d: s.amount=float(d['amount'])
        if 'startDate' in d: s.start_date=date.fromisoformat(d['startDate'])
        if 'renewalDate' in d: s.renewal_date=date.fromisoformat(d['renewalDate'])
        log(uid(),'Subscription updated',f'Updated {s.name}'); db.session.commit(); return jsonify(item=ser(s))
    @app.get('/api/dashboard')
    @jwt_required()
    def dashboard():
        uidv=uid(); ss=[s for s in user_subs(uidv) if s.status.lower() in ('active','free trial')]; today=date.today()
        generate_reminders(uidv)
        upcoming=sorted([s for s in ss if 0 <= (s.renewal_date-today).days <=30],key=lambda s:s.renewal_date)[:6]; m=sum(monthly(s) for s in ss); cats={}
        for s in ss: cats[s.category]=cats.get(s.category,0)+monthly(s)
        return jsonify(stats={'active':len(ss),'monthly':round(m,2),'yearly':round(m*12,2),'upcoming':len(upcoming),'potentialSavings':round(m*0.12,2)},upcoming=[ser(s) for s in upcoming],subscriptions=[ser(s) for s in ss],categories=[{'name':k,'value':round(v,2)} for k,v in cats.items()],trend=[],notifications=[{'title':n.title,'message':n.message} for n in Notification.query.filter_by(user_id=uidv).order_by(Notification.created_at.desc()).limit(5)])
    @app.post('/api/bills/extract')
    @jwt_required()
    def extract():
        f=request.files.get('file'); text=''
        if f:
            filename=secure_filename(f.filename or '')
            if Path(filename).suffix.lower() not in ('.pdf','.jpg','.jpeg','.png'): return jsonify(error='Upload a PDF, JPG, JPEG, or PNG file.'),400
            path=Path(app.config['UPLOAD_FOLDER'])/f'{uid()}_{datetime.utcnow().timestamp()}_{filename}'; f.save(path)
            try:
                if path.suffix.lower()=='.pdf':
                    import fitz
                    doc=fitz.open(path); text='\n'.join(p.get_text() for p in doc)
                    if not text.strip():
                        from PIL import Image
                        import pytesseract
                        pages=[]
                        for p in doc:
                            pix=p.get_pixmap(matrix=fitz.Matrix(2,2),alpha=False)
                            pages.append(pytesseract.image_to_string(Image.frombytes('RGB',[pix.width,pix.height],pix.samples)))
                        text='\n'.join(pages)
                else:
                    from PIL import Image
                    try:
                        import pytesseract
                        text=pytesseract.image_to_string(Image.open(path))
                    except Exception: text=''
            except Exception: text=''
        else: filename='demo-bill.txt'
        item={'name':'Streamly Plus','category':'Entertainment','amount':1299,'currency':'INR','frequency':'Monthly','startDate':date.today().isoformat(),'renewalDate':advance(date.today(),'Monthly').isoformat(),'paymentMethod':'','status':'Active','notes':'Extracted from uploaded bill'}
        api=os.getenv('GEMINI_API_KEY')
        if api and text:
            try:
                from google import genai
                client=genai.Client(api_key=api); response=client.models.generate_content(model='gemini-2.0-flash',contents=f'Return only JSON with name,category,amount,currency,frequency,billingDate,nextRenewalDate. Extract from this bill text:\n{text[:12000]}'); raw=re.search(r'\{.*\}',response.text,re.S).group(); parsed=json.loads(raw); item.update({k:v for k,v in parsed.items() if v not in (None,'')}); item['startDate']=str(item.get('billingDate') or date.today().isoformat())[:10]; item['renewalDate']=str(item.get('nextRenewalDate') or advance(date.today(),item.get('frequency','Monthly')).isoformat())[:10]
            except Exception: pass
        try:
            item['amount']=float(item['amount'])
            if item['amount'] < 0 or not item.get('name'): raise ValueError()
        except Exception:
            item={'name':'','category':'Other','amount':0,'currency':'INR','frequency':'Monthly','startDate':date.today().isoformat(),'renewalDate':advance(date.today(),'Monthly').isoformat(),'paymentMethod':'','status':'Active','notes':'Please enter the bill details manually.'}
        bill=UploadedBill(user_id=uid(),filename=filename,extracted_json=json.dumps(item)); db.session.add(bill); log(uid(),'Bill extraction','Bill processed; awaiting user review','Needs review'); db.session.commit(); return jsonify(item=item,billId=bill.id,mode='gemini' if api and text else 'demo',message='Review these details before saving.')
    @app.get('/api/analytics')
    @jwt_required()
    def analytics():
        ss=[s for s in user_subs(uid()) if s.status.lower() in ('active','free trial')]; cats={}
        for s in ss: cats[s.category]=cats.get(s.category,0)+monthly(s)
        return jsonify(monthly=round(sum(monthly(s) for s in ss),2),yearly=round(sum(monthly(s) for s in ss)*12,2),categories=[{'name':k,'value':v} for k,v in cats.items()],top=[ser(s) for s in sorted(ss,key=monthly,reverse=True)[:8]],trend=[])
    @app.get('/api/renewals')
    @jwt_required()
    def renewals(): return jsonify(items=[ser(s) for s in user_subs(uid())])
    def find_duplicates(user):
        ss=user_subs(user); found=[]
        for i,a in enumerate(ss):
            for b in ss[i+1:]:
                same=re.sub(r'\W','',a.name.lower())==re.sub(r'\W','',b.name.lower()); close=abs(a.amount-b.amount)<=max(1,a.amount*.03)
                if same or (a.category==b.category and close and a.frequency==b.frequency):
                    if not DuplicateReview.query.filter_by(user_id=user,subscription_id=a.id,matched_id=b.id).first():
                        r=DuplicateReview(user_id=user,subscription_id=a.id,matched_id=b.id,reason='Same normalized service name' if same else 'Similar category, amount, and billing frequency'); db.session.add(r); found.append(r)
        return found
    @app.get('/api/duplicates')
    @jwt_required()
    def duplicates():
        rows=DuplicateReview.query.filter_by(user_id=uid()).all(); return jsonify(items=[{'id':r.id,'reason':r.reason,'status':r.status,'first':ser(db.session.get(Subscription,r.subscription_id)) if db.session.get(Subscription,r.subscription_id) else None,'second':ser(db.session.get(Subscription,r.matched_id)) if db.session.get(Subscription,r.matched_id) else None} for r in rows if db.session.get(Subscription,r.subscription_id) and db.session.get(Subscription,r.matched_id)])
    @app.patch('/api/duplicates/<int:rid>')
    @jwt_required()
    def duplicate_review(rid):
        r=DuplicateReview.query.filter_by(id=rid,user_id=uid()).first_or_404(); r.status=(request.get_json() or {}).get('status','Dismissed'); log(uid(),'Duplicate review',f'{r.status} duplicate suggestion'); db.session.commit(); return jsonify(ok=True)
    @app.get('/api/notifications')
    @jwt_required()
    def notifications(): return jsonify(items=[{'id':n.id,'title':n.title,'message':n.message,'dueDate':n.due_date.isoformat() if n.due_date else None,'read':n.read} for n in Notification.query.filter_by(user_id=uid()).order_by(Notification.created_at.desc()).all()])
    @app.get('/api/activity')
    @jwt_required()
    def activity(): return jsonify(items=[{'action':a.action,'description':a.description,'status':a.status,'createdAt':a.created_at.isoformat()} for a in AuditLog.query.filter_by(user_id=uid()).order_by(AuditLog.created_at.desc()).limit(100)])
    @app.get('/api/approvals')
    @jwt_required()
    def approvals(): return jsonify(items=[{'id':a.id,'action':a.action,'description':a.description,'status':a.status,'decidedAt':a.decided_at.isoformat() if a.decided_at else None} for a in ApprovalRequest.query.filter_by(user_id=uid()).order_by(ApprovalRequest.id.desc()).all()])
    @app.post('/api/approvals')
    @jwt_required()
    def approval_create():
        d=request.get_json() or {}; a=ApprovalRequest(user_id=uid(),action=d.get('action','Review'),description=d.get('description','')); db.session.add(a); log(uid(),'Approval requested',a.description,'Pending'); db.session.commit(); return jsonify(id=a.id,status=a.status),201
    @app.patch('/api/approvals/<int:aid>')
    @jwt_required()
    def approval_decide(aid):
        a=ApprovalRequest.query.filter_by(id=aid,user_id=uid()).first_or_404(); status=(request.get_json() or {}).get('status');
        if status not in ('Approved','Rejected'): return jsonify(error='Decision must be Approved or Rejected.'),400
        a.status=status; a.decided_at=datetime.utcnow(); log(uid(),f'Approval {status.lower()}',a.description,status); db.session.commit(); return jsonify(ok=True)
    @app.post('/api/ai/chat')
    @jwt_required()
    def chat():
        d=request.get_json() or {}; question=d.get('message',''); ss=[s for s in user_subs(uid()) if s.status.lower() in ('active','free trial')]; total=sum(monthly(s) for s in ss); top=sorted(ss,key=monthly,reverse=True)[:3]; upcoming=sorted([s for s in ss if s.renewal_date>=date.today()],key=lambda s:s.renewal_date)[:5]
        answer=f"Your recurring spend is ₹{total:,.0f} per month (about ₹{total*12:,.0f} per year) across {len(ss)} active subscriptions. "
        if any(k in question.lower() for k in ('renew','upcoming','week')): answer+='Upcoming renewals: '+(', '.join(f'{s.name} on {s.renewal_date:%b %d}' for s in upcoming) or 'none scheduled')+'.'
        elif any(k in question.lower() for k in ('expensive','costliest','top')): answer+='Your highest recurring costs are '+(', '.join(f'{s.name} (₹{monthly(s):,.0f}/mo)' for s in top) or 'none yet')+'.'
        else: answer+=f'Your estimated annual review opportunity is around ₹{total*1.44:,.0f}, based on a 12% planning estimate. Review services before making any changes.'
        api=os.getenv('GEMINI_API_KEY')
        if api:
            try:
                from google import genai
                answer=genai.Client(api_key=api).models.generate_content(model='gemini-2.0-flash',contents=f'Explain this computed answer simply and accurately. Do not change numbers or recommend action as if executed. User question: {question}\nVerified result: {answer}').text
            except Exception: pass
        db.session.add_all([ChatHistory(user_id=uid(),role='user',message=question),ChatHistory(user_id=uid(),role='assistant',message=answer)]); db.session.commit(); return jsonify(answer=answer)
    @app.route('/api/settings',methods=['GET','PUT'])
    @jwt_required()
    def settings():
        u=db.session.get(User,uid())
        if request.method=='PUT':
            d=request.get_json() or {}; u.name=(d.get('name') or u.name).strip(); u.currency=d.get('currency','INR'); db.session.commit()
        return jsonify(name=u.name,email=u.email,currency=u.currency)
    @app.errorhandler(404)
    def not_found(e): return jsonify(error='Record not found.'),404
    return app

app=app_factory()
if __name__=='__main__':
    from apscheduler.schedulers.background import BackgroundScheduler
    scheduler=BackgroundScheduler(); scheduler.add_job(scheduled_reminders,'interval',hours=1,id='renewal-reminders',replace_existing=True); scheduler.start()
    app.run(port=int(os.getenv('PORT',5000)),debug=os.getenv('FLASK_DEBUG')=='1',use_reloader=False)
