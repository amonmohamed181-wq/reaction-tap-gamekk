# app.py
import os
import time
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, flash, session
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, logout_user, login_required, current_user
from passlib.hash import pbkdf2_sha256

# ---------- إعدادات ثابتة ----------
ADMIN_SECRET = "010554088478"   # كلمة/رمز دخول الأدمن (اللي هتدخله في صفحة دخول الأدمن)
CASH_NUMBER = "01044101582"     # رقم الكاش اللي يبان في صفحة الدفع
ENTRY_FEE = 40
MAX_PLAYERS = 5000
PRIZE_AMOUNT = 400
QUESTION_TIME_SECONDS = 15      # <-- التعديل: 15 ثانية لكل سؤال
MAX_MISTAKES = 3               # <-- التعديل: 3 أخطاء = حظر نهائي

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "change-this-secret")
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///quiz_game.db"
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"

# ---------- Models ----------
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    phone = db.Column(db.String(30), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    payment_status = db.Column(db.String(20), default="unpaid")  # unpaid / pending / approved / rejected
    can_start = db.Column(db.Boolean, default=False)
    mistakes = db.Column(db.Integer, default=0)
    finished = db.Column(db.Boolean, default=False)
    total_time_ms = db.Column(db.Integer, default=0)
    perfect = db.Column(db.Boolean, default=False)
    prize_requested = db.Column(db.Boolean, default=False)
    banned = db.Column(db.Boolean, default=False)

    def set_password(self, pw):
        self.password_hash = pbkdf2_sha256.hash(pw)

    def check_password(self, pw):
        return pbkdf2_sha256.verify(pw, self.password_hash)

class PaymentRequest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    to_cash_number = db.Column(db.String(30))
    from_cash_number = db.Column(db.String(30))
    amount = db.Column(db.Integer)
    ref_code = db.Column(db.String(128))
    status = db.Column(db.String(20), default="pending")  # pending / approved / rejected
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship("User", backref="payments")

class PrizeRequest(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    cash_number = db.Column(db.String(30))
    amount = db.Column(db.Integer, default=PRIZE_AMOUNT)
    status = db.Column(db.String(20), default="pending")  # pending / approved / rejected
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    user = db.relationship("User", backref="prizes")

class Question(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    q = db.Column(db.Text, nullable=False)
    a1 = db.Column(db.Text, nullable=False)
    a2 = db.Column(db.Text, nullable=False)
    a3 = db.Column(db.Text, nullable=False)
    a4 = db.Column(db.Text, nullable=False)
    correct = db.Column(db.Integer, nullable=False)  # 1..4

# ---------- login loader ----------
@login_manager.user_loader
def load_user(user_id):
    try:
        return User.query.get(int(user_id))
    except:
        return None

# ---------- أدوات مساعدة ----------
def players_count():
    return User.query.count()

def group_of_user(user_id):
    return ((user_id - 1) // 1000) + 1

# ---------- تهيئة أسئلة (40 سؤال - اختيارات) ----------
def seed_questions():
    if Question.query.count() > 0:
        return
    qs = [
        {"q":"ما هو أكبر كوكب في المجموعة الشمسية؟","a1":"الأرض","a2":"المريخ","a3":"زحل","a4":"المشتري","c":4},
        {"q":"في أي عام أبحر كريستوفر كولومبوس إلى الأمريكتين؟","a1":"1492","a2":"1502","a3":"1607","a4":"1480","c":1},
        {"q":"من مؤلف رواية الحرب والسلام؟","a1":"تولستوي","a2":"دوستويفسكي","a3":"تشارلز ديكنز","a4":"هاربر لي","c":1},
        {"q":"ما هي عاصمة اليابان؟","a1":"أوساكا","a2":"طوكيو","a3":"كيوتو","a4":"هوكايدو","c":2},
        {"q":"من وضع نظرية النسبية؟","a1":"نيوتن","a2":"آينشتاين","a3":"تسلا","a4":"جاليليو","c":2},
        {"q":"ما أكبر قارة من حيث المساحة؟","a1":"أفريقيا","a2":"أوروبا","a3":"آسيا","a4":"أمريكا الشمالية","c":3},
        {"q":"أي مسرحية من تأليف شكسبير؟","a1":"روميو وجولييت","a2":"مئة عام من العزلة","a3":"الجريمة والعقاب","a4":"رأس المال","c":1},
        {"q":"من هو أول رئيس للولايات المتحدة؟","a1":"جورج واشنطن","a2":"توماس جيفرسون","a3":"أبراهام لنكولن","a4":"جون كينيدي","c":1},
        {"q":"ما هو الرمز الكيميائي للأكسجين؟","a1":"O","a2":"Ox","a3":"Og","a4":"On","c":1},
        {"q":"ما أطول نهر في العالم حسب بعض المصادر؟","a1":"النيل","a2":"الأمازون","a3":"اليانغتسي","a4":"الميسيسيبي","c":1},
        {"q":"من اكتشف القانون العام للجاذبية؟","a1":"نيوتن","a2":"آينشتاين","a3":"غاليلو","a4":"كبلر","c":1},
        {"q":"أقرب كوكب إلى الشمس؟","a1":"الزهرة","a2":"عطارد","a3":"المريخ","a4":"الأرض","c":2},
        {"q":"من اكتشف البنسيلين؟","a1":"لويس باستور","a2":"ألكسندر فليمنج","a3":"ماري كوري","a4":"داروين","c":2},
        {"q":"ما أكبر جزيرة في العالم؟","a1":"مدغشقر","a2":"غرينلاند","a3":"بورنيو","a4":"جزيرة ونكا","c":2},
        {"q":"ما اسم أعمق نقطة في المحيط؟","a1":"خندق تونغا","a2":"خندق مارينا يا","a3":"خندق الفلبين","a4":"خندق كيرماديك","c":2},
        {"q":"ما هي عملة اليابان؟","a1":"الين","a2":"اليوان","a3":"الروبل","a4":"الدولار","c":1},
        {"q":"أي قارة ليس لها سكان أصليين دائمين؟","a1":"أنتاركتيكا","a2":"أستراليا","a3":"آسيا","a4":"أوروبا","c":1},
        {"q":"من رسم لوحة الموناليزا؟","a1":"رافائيل","a2":"ميكيلانجيلو","a3":"ليوناردو دافنشي","a4":"تيتيان","c":3},
        {"q":"ما عاصمة كندا؟","a1":"تورونتو","a2":"مونتريال","a3":"أوتاوا","a4":"فانكوفر","c":3},
        {"q":"ما أكبر بحر داخلي في العالم؟","a1":"بحر آرال","a2":"البحر الأسود","a3":"بحر قزوين","a4":"البحر الميت","c":3},
        {"q":"أي الكائنات التالية ليس ثدييًا؟","a1":"النعامة","a2":"الخفاش","a3":"الحوت","a4":"الكلب","c":1},
        {"q":"ما هو الرمز الكيميائي للحديد؟","a1":"Fr","a2":"Fe","a3":"Ir","a4":"In","c":2},
        {"q":"ما اللغة الأكثر تحدثًا على مستوى العالم؟","a1":"الإنجليزية","a2":"الإسبانية","a3":"الصينية المندرينية","a4":"الهندية","c":3},
        {"q":"من اكتشف الدورة الدموية الصغرى؟","a1":"ابن النفيس","a2":"ابن سينا","a3":"جالينوس","a4":"الرازي","c":1},
        {"q":"ما عاصمة إثيوبيا؟","a1":"نيروبي","a2":"أديس أبابا","a3":"هراري","a4":"كمبالا","c":2},
        {"q":"أكبر صحراء رملية في العالم؟","a1":"الربع الخالي","a2":"جوبي","a3":"الصحارى الكبرى","a4":"كالاهاري","c":3},
        {"q":"عمر الأرض التقريبي؟","a1":"4.5 مليار سنة","a2":"1.2 مليار سنة","a3":"600 مليون سنة","a4":"10 مليار سنة","c":1},
        {"q":"من لقب بأبي الطب؟","a1":"جالينوس","a2":"هيبوقراط","a3":"ابن سينا","a4":"الرازي","c":2},
        {"q":"من أسس الدولة الأموية؟","a1":"معاوية بن أبي سفيان","a2":"عبد الملك بن مروان","a3":"مروان","a4":"يزيد","c":1},
        {"q":"أكبر محيط على وجه الأرض؟","a1":"المحيط الهادي","a2":"المحيط الأطلسي","a3":"المحيط الهندي","a4":"المحيط المتجمد الشمالي","c":1},
        {"q":"أقوى عظم في جسم الإنسان؟","a1":"عظم الفخذ","a2":"القص","a3":"عظم الساعد","a4":"عظم الظنبوب","c":1},
        {"q":"أي غاز يُستخدم في البالونات الآمنة دون الاشتعال؟","a1":"الهيدروجين","a2":"الهيليوم","a3":"الأكسجين","a4":"النيون","c":2},
        {"q":"أي مدينة تمتد بين قارتين؟","a1":"موسكو","a2":"إسطنبول","a3":"باريس","a4":"مدريد","c":2},
        {"q":"من أول من سافر إلى القمر؟","a1":"يوري غاغارين","a2":"نيل أرمسترونغ","a3":"باز ألدرين","a4":"مايكل كولينز","c":2},
        {"q":"ما اسم أكبر حيوان بري؟","a1":"الفيل","a2":"الزرافة","a3":"وحيد القرن","a4":"الجاموس","c":1},
        {"q":"أين يقع معبد الكرنك؟","a1":"الأقصر","a2":"الفيوم","a3":"القاهرة","a4":"الأسكندرية","c":1},
        {"q":"ما عنصر الجدول الدوري الذي رمزه 'Au'؟","a1":"الفضة","a2":"الذهب","a3":"النحاس","a4":"الألمنيوم","c":2},
        {"q":"ما أكبر بحيرة في العالم من حيث المساحة؟","a1":"بحر قزوين","a2":"بحيرة سوبيريور","a3":"بحيرة فيكتوريا","a4":"بحيرة تانجانيقا","c":1},
        {"q":"ما اسم أسرع طائرة ركاب في التاريخ؟","a1":"كونكورد","a2":"إيرباص A380","a3":"بوينغ 747","a4":"سبايس جت","c":1},
        {"q":"ما العملة الرسمية في المملكة المتحدة؟","a1":"اليورو","a2":"الجنيه الإسترليني","a3":"الدولار","a4":"الفرنك","c":2},
    ]
    for it in qs:
        q = Question(q=it["q"], a1=it["a1"], a2=it["a2"], a3=it["a3"], a4=it["a4"], correct=it["c"])
        db.session.add(q)
    db.session.commit()

with app.app_context():
    db.create_all()
    seed_questions()

# ---------- Routes ----------
@app.route("/")
def home():
    return render_template("index.html", cash=CASH_NUMBER, fee=ENTRY_FEE, maxp=MAX_PLAYERS)

@app.route("/register", methods=["GET","POST"])
def register():
    if request.method == "POST":
        if players_count() >= MAX_PLAYERS:
            flash("عفواً تم الوصول للحد الأقصى من اللاعبين.", "danger")
            return redirect(url_for("home"))
        name = request.form.get("name","").strip()
        phone = request.form.get("phone","").strip()
        password = request.form.get("password","")
        if not (name and phone and password):
            flash("أكمل جميع الحقول.", "warning")
            return redirect(url_for("register"))
        if User.query.filter_by(phone=phone).first():
            flash("الرقم مسجل من قبل.", "danger")
            return redirect(url_for("register"))
        u = User(name=name, phone=phone)
        u.set_password(password)
        db.session.add(u)
        db.session.commit()
        flash("تم التسجيل بنجاح. الآن قم بالدفع لإزالة الإعلانات.", "success")
        return redirect(url_for("login"))
    return render_template("register.html")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        phone = request.form.get("phone","").strip()
        password = request.form.get("password","")
        user = User.query.filter_by(phone=phone).first()
        if user:
            if user.banned:
                flash("تم حظرك نهائياً ولا يمكنك الدخول.", "danger")
                return redirect(url_for("login"))
            if user.check_password(password):
                login_user(user)
                return redirect(url_for("waiting"))
        flash("رقم أو كلمة مرور غير صحيحة.", "danger")
    return render_template("login.html")

@app.route("/logout")
@login_required
def logout():
    logout_user()
    session.pop("admin", None)
    return redirect(url_for("home"))

# --------- Payment ----------
@app.route("/payment", methods=["GET","POST"])
@login_required
def payment():
    existing = PaymentRequest.query.filter_by(user_id=current_user.id, status="pending").first()
    if request.method == "POST":
        from_num = request.form.get("from_number","").strip()
        ref = request.form.get("ref","").strip()
        if existing:
            flash("هناك طلب دفع قيد الانتظار.", "warning")
            return redirect(url_for("waiting"))
        pr = PaymentRequest(user_id=current_user.id, to_cash_number=CASH_NUMBER,
                            from_cash_number=from_num, amount=ENTRY_FEE, ref_code=ref, status="pending")
        current_user.payment_status = "pending"
        db.session.add(pr)
        db.session.commit()
        flash("تم إرسال طلب الدفع للإدمن. انتظر الموافقة.", "info")
        return redirect(url_for("waiting"))
    return render_template("payment.html", cash=CASH_NUMBER, fee=ENTRY_FEE, existing=existing)

@app.route("/waiting")
@login_required
def waiting():
    return render_template("waiting.html", can_start=current_user.can_start, pay_status=current_user.payment_status)

# ---------- Game (one question at a time) ----------
import math
import time as _time

@app.route("/game", methods=["GET","POST"])
@login_required
def game():
    # ممنوع إذا محظور
    if current_user.banned:
        flash("حسابك محظور نهائياً.", "danger")
        return redirect(url_for("home"))

    # مش مفعل (لم يدفع أو الأدمن لم يوافق)
    if not current_user.can_start:
        flash("لم تتم الموافقة بعد. يرجى انتظار الأدمن.", "warning")
        return redirect(url_for("waiting"))

    # احصل على كل الأسئلة مرتبة
    qs = Question.query.order_by(Question.id.asc()).all()
    total_q = len(qs)
    # ابدأ اللعبة لو لم تبدأ مسبقًا
    if "q_index" not in session:
        session["q_index"] = 0
        current_user.mistakes = 0
        current_user.finished = False
        current_user.total_time_ms = 0
        current_user.perfect = False
        db.session.commit()

    idx = session["q_index"]
    if idx >= total_q:
        # انتهت الأسئلة
        flash("انتهت الأسئلة.", "info")
        return redirect(url_for("waiting"))

    question = qs[idx]

    if request.method == "POST":
        # حساب الزمن الفعلي (server-side) للتحقق
        start_ts = session.get("start_ts", None)
        elapsed_ms = 0
        if start_ts:
            elapsed_ms = int((time.time() - start_ts)*1000)
        # يأخذ الاختيار
        choice = request.form.get("choice", None)
        correct = question.correct
        wrong = False
        if start_ts is None or elapsed_ms > QUESTION_TIME_SECONDS*1000:
            # انتهاء الوقت => يعتبر خطأ
            wrong = True
        else:
            try:
                ch = int(choice)
                if ch != correct:
                    wrong = True
            except:
                wrong = True

        if wrong:
            current_user.mistakes += 1
            db.session.commit()
            if current_user.mistakes >= MAX_MISTAKES:
                current_user.banned = True
                db.session.commit()
                flash("تم حظرك نهائياً بعد 3 أخطاء.", "danger")
                # نظف الجلسة
                session.pop("q_index", None)
                session.pop("start_ts", None)
                return redirect(url_for("home"))
            flash(f"إجابة خاطئة. الأخطاء: {current_user.mistakes}/{MAX_MISTAKES}", "warning")
        else:
            # إجابة صحيحة: نحسب الزمن ونجمعه
            current_user.total_time_ms += elapsed_ms
            db.session.commit()

        # ننتقل للسؤال التالي
        session["q_index"] = idx + 1
        # إعادة تعيين بداية الوقت للسؤال التالي
        session["start_ts"] = time.time()
        # إذا انتهت الأسئلة:
        if session["q_index"] >= total_q:
            # نحدد إن اللاعب انتهى
            current_user.finished = True
            current_user.perfect = (current_user.mistakes == 0)
            db.session.commit()
            session.pop("start_ts", None)
            session.pop("q_index", None)
            if current_user.perfect:
                flash("انتهيت بدون أخطاء! يمكنك طلب الجائزة.", "success")
                return redirect(url_for("claim_prize"))
            else:
                flash("انتهت المسابقة ولكنك لست من الفائزين (يوجد أخطاء).", "info")
                return redirect(url_for("waiting"))

        return redirect(url_for("game"))

    # GET: عرض السؤال الحالي + ضبط زمن البداية
    session["start_ts"] = time.time()
    idx = session["q_index"]
    q = qs[idx]
    return render_template("game.html",
                           question=q,
                           index=idx+1,
                           total=total_q,
                           per_q_seconds=QUESTION_TIME_SECONDS,
                           max_mistakes=MAX_MISTAKES)

# ---------- claim prize ----------
@app.route("/claim_prize", methods=["GET","POST"])
@login_required
def claim_prize():
    if not current_user.finished:
        return redirect(url_for("waiting"))
    if not current_user.perfect:
        return render_template("not_winner.html")
    if current_user.prize_requested:
        flash("لقد قدمت طلب استلام الجائزة بالفعل.", "info")
        return redirect(url_for("waiting"))
    if request.method == "POST":
        cash_num = request.form.get("cash_num","").strip()
        if not cash_num:
            flash("أدخل رقم الكاش.", "warning")
            return redirect(url_for("claim_prize"))
        pr = PrizeRequest(user_id=current_user.id, cash_number=cash_num, amount=PRIZE_AMOUNT, status="pending")
        current_user.prize_requested = True
        db.session.add(pr)
        db.session.commit()
        flash("تم إرسال طلب الجائزة للإدمن.", "success")
        return redirect(url_for("waiting"))
    return render_template("claim_prize.html", prize=PRIZE_AMOUNT)

# ---------- winners ----------
@app.route("/winners")
def winners():
    winners = db.session.execute(
        db.select(User, PrizeRequest)
        .join(PrizeRequest, PrizeRequest.user_id == User.id)
        .where(PrizeRequest.status == "approved")
        .order_by(PrizeRequest.created_at.desc())
        .limit(100)
    ).all()
    return render_template("winners.html", winners=winners)

# ---------- Admin login (separate page) ----------
@app.route("/admin-login", methods=["GET","POST"])
def admin_login():
    if request.method == "POST":
        code = request.form.get("code","").strip()
        if code == ADMIN_SECRET:
            session["admin"] = True
            flash("تم تسجيل دخول الأدمن.", "success")
            return redirect(url_for("admin_dashboard"))
        flash("كود الأدمن غير صحيح.", "danger")
    return render_template("admin_login.html")

def admin_required(f):
    from functools import wraps
    @wraps(f)
    def wrap(*args, **kwargs):
        if not session.get("admin"):
            flash("يجب تسجيل دخول الأدمن أولاً.", "warning")
            return redirect(url_for("admin_login"))
        return f(*args, **kwargs)
    return wrap

@app.route("/admin/dashboard")
@admin_required
def admin_dashboard():
    pending_pay = PaymentRequest.query.filter_by(status="pending").order_by(PaymentRequest.created_at.asc()).all()
    pending_prize = PrizeRequest.query.filter_by(status="pending").order_by(PrizeRequest.created_at.asc()).all()
    users_count = players_count()
    return render_template("admin_dashboard.html",
                           pending_pay=pending_pay,
                           pending_prize=pending_prize,
                           max_players=MAX_PLAYERS,
                           users_count=users_count)

@app.route("/admin/approve-payment/<int:pid>", methods=["POST"])
@admin_required
def approve_payment(pid):
    reqp = PaymentRequest.query.get_or_404(pid)
    reqp.status = "approved"
    user = User.query.get(reqp.user_id)
    if user:
        user.payment_status = "approved"
        user.can_start = True
    db.session.commit()
    flash("تمت الموافقة على الدفع وفتح زر ابدأ.", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/reject-payment/<int:pid>", methods=["POST"])
@admin_required
def reject_payment(pid):
    reqp = PaymentRequest.query.get_or_404(pid)
    reqp.status = "rejected"
    user = User.query.get(reqp.user_id)
    if user:
        user.payment_status = "rejected"
        user.can_start = False
    db.session.commit()
    flash("تم رفض الدفع.", "warning")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/approve-prize/<int:rid>", methods=["POST"])
@admin_required
def approve_prize(rid):
    pr = PrizeRequest.query.get_or_404(rid)
    pr.status = "approved"
    db.session.commit()
    flash("تم اعتماد الجائزة.", "success")
    return redirect(url_for("admin_dashboard"))

@app.route("/admin/reject-prize/<int:rid>", methods=["POST"])
@admin_required
def reject_prize(rid):
    pr = PrizeRequest.query.get_or_404(rid)
    pr.status = "rejected"
    db.session.commit()
    flash("تم رفض الجائزة.", "warning")
    return redirect(url_for("admin_dashboard"))

# ---------- Run ----------
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
