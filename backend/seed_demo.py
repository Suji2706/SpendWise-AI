"""Create a local demo account and sample subscriptions."""
from datetime import date, timedelta
from app import app, db, User, Subscription
from werkzeug.security import generate_password_hash

with app.app_context():
    user = User.query.filter_by(email='demo@spendwise.ai').first()
    if not user:
        user = User(name='Alex Morgan', email='demo@spendwise.ai', password=generate_password_hash('Spendwise123'))
        db.session.add(user); db.session.flush()
    if not Subscription.query.filter_by(user_id=user.id).first():
        today = date.today()
        for name, cat, amount, days in [('Streamly Plus','Entertainment',1299,3),('Notion Plus','Productivity',850,9),('CloudBox','Utilities',499,15),('FitLife','Health',599,24)]:
            db.session.add(Subscription(user_id=user.id,name=name,category=cat,amount=amount,currency='INR',frequency='Monthly',start_date=today,renewal_date=today+timedelta(days=days)))
    db.session.commit()
    print('Demo ready: demo@spendwise.ai / Spendwise123')
