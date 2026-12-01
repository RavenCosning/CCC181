import os

from dotenv import load_dotenv
from flask import Flask, abort, flash, redirect, render_template, request, url_for
from flask_migrate import Migrate
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from models import Barber, Service, Ticket, User, db
from queries import (barber_no_shows, call_next_ticket, daily_summary,
                     queue_position, services_today, waiting_list)

load_dotenv()

"""TrimLine: a walk-in queue for a barbershop.

Run it with:
    flask --app app run --debug
"""

app = Flask(__name__)
app.secret_key = "dev-only-change-me"

app.config["SQLALCHEMY_DATABASE_URI"] = os.environ["DATABASE_URL"]
app.config["SQLALCHEMY_ECHO"] = os.environ.get("SQLALCHEMY_ECHO") == "1"

db.init_app(app)
migrate = Migrate(app, db)
from api import api  # noqa: E402

app.register_blueprint(api)

STAFF_ACTIONS = {"call": "called", "serve": "served", "no-show": "no-show"}


def all_services():
    return db.session.scalars(db.select(Service).order_by(Service.name)).all()


def active_services():
    stmt = db.select(Service).filter_by(active=True).order_by(Service.name)
    return db.session.scalars(stmt).all()


@app.route("/")
def index():
    return render_template("index.html")


@app.get("/join")
def join_form():
    return render_template("join.html", services=active_services(), form={}, errors={})


@app.post("/join")
def join():
    form = request.form
    name = form.get("name", "").strip()
    email = form.get("email", "").strip().lower()
    service_id = form.get("service_id", type=int)
    service = db.session.get(Service, service_id) if service_id else None

    errors = {}
    if not name or len(name) > 80:
        errors["name"] = "Enter your name (up to 80 characters)."
    if "@" not in email or len(email) > 120:
        errors["email"] = "Enter a valid email address."
    if service is None or not service.active:
        errors["service_id"] = "Choose a service."

    if errors:
        flash("Please fix the highlighted fields.", "danger")
        return render_template("join.html", services=active_services(),
                               form=form, errors=errors), 400

    user = db.session.scalar(db.select(User).filter_by(email=email))
    if user is None:
        user = User(name=name, email=email)
    ticket = Ticket(user=user, service=service)
    db.session.add(ticket)
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        flash("Something went wrong saving your ticket. Please try again.", "danger")
        return render_template("join.html", services=active_services(),
                               form=form, errors={}), 409

    flash(f"You joined the queue. Your ticket is #{ticket.id}.", "success")
    return redirect(url_for("ticket", ticket_id=ticket.id))


@app.get("/queue/<int:ticket_id>")
def ticket(ticket_id):
    t = db.get_or_404(Ticket, ticket_id)
    position, in_line = queue_position(t.id)
    return render_template("ticket.html", ticket=t, service=t.service,
                           position=position, in_line=in_line)


@app.get("/queue/<int:ticket_id>/status.json")
def ticket_status(ticket_id):
    t = db.get_or_404(Ticket, ticket_id)
    position, in_line = queue_position(t.id)
    return {"status": t.status, "position": position, "in_line": in_line}


@app.post("/queue/<int:ticket_id>/leave")
def leave(ticket_id):
    t = db.get_or_404(Ticket, ticket_id)
    if t.status == "waiting":
        t.status = "left"
        db.session.commit()
    flash("You left the queue.", "info")
    return redirect(url_for("index"))


def valid_barber_id(barber_id):
    """Return the id if it belongs to an active barber, otherwise None."""
    barber = db.session.get(Barber, barber_id) if barber_id else None
    return barber.id if barber and barber.active else None


@app.get("/staff")
def staff_dashboard():
    service_id = request.args.get("service_id", type=int)
    barber_id = valid_barber_id(request.args.get("barber_id", type=int))
    queue = waiting_list(service_id)
    barbers = db.session.scalars(
        db.select(Barber).filter_by(active=True).order_by(Barber.name)).all()
    return render_template("staff.html", queue=queue, services=all_services(),
                           selected=service_id, barbers=barbers, barber_id=barber_id)

@app.get("/staff/reports")
def staff_reports():
    return render_template("reports.html", days=daily_summary(),
                           services=services_today(), barbers=barber_no_shows())

@app.post("/staff/call-next")
def call_next():
    service_id = request.form.get("service_id", type=int)
    barber_id = valid_barber_id(request.form.get("barber_id", type=int))
    ticket_id = call_next_ticket(service_id, barber_id)
    if ticket_id is None:
        flash("Nobody is waiting.", "warning")
    else:
        t = db.session.get(Ticket, ticket_id)
        flash(f"Ticket #{t.id} ({t.user.name}) called.", "info")
    return redirect(url_for("staff_dashboard", service_id=service_id, barber_id=barber_id))


@app.post("/staff/tickets/<int:ticket_id>/<action>")
def staff_action(ticket_id, action):
    new_status = STAFF_ACTIONS.get(action)
    if new_status is None:
        abort(404)
    t = db.get_or_404(Ticket, ticket_id)
    t.status = new_status
    barber_id = valid_barber_id(request.form.get("barber_id", type=int))
    if new_status == "called":
        t.called_at = func.now()
        if barber_id:
            t.barber_id = barber_id
    db.session.commit()
    flash(f"Ticket #{ticket_id} marked {new_status}.", "info")
    return redirect(url_for("staff_dashboard", barber_id=barber_id))


@app.post("/staff/tickets/<int:ticket_id>/delete")
def delete_ticket(ticket_id):
    t = db.get_or_404(Ticket, ticket_id)
    db.session.delete(t)
    db.session.commit()
    flash(f"Ticket #{ticket_id} was deleted.", "warning")
    return redirect(url_for("staff_dashboard"))


@app.get("/staff/services")
def services_list():
    services = all_services()
    return render_template("services.html", services=services)


@app.post("/staff/services")
def service_create():
    name = request.form.get("name", "").strip()
    minutes = request.form.get("avg_minutes", type=int)
    if not name or len(name) > 60 or not minutes or minutes <= 0:
        flash("Enter a name (up to 60 characters) and minutes greater than 0.", "danger")
        return redirect(url_for("services_list"))
    db.session.add(Service(name=name, avg_minutes=minutes))
    try:
        db.session.commit()
        flash(f"Service \u201c{name}\u201d added.", "success")
    except IntegrityError:
        db.session.rollback()
        flash(f"A service named \u201c{name}\u201d already exists.", "danger")
    return redirect(url_for("services_list"))


@app.post("/staff/services/<int:service_id>")
def service_edit(service_id):
    s = db.get_or_404(Service, service_id)
    name = request.form.get("name", "").strip()
    minutes = request.form.get("avg_minutes", type=int)
    if not name or len(name) > 60 or not minutes or minutes <= 0:
        flash("Enter a name (up to 60 characters) and minutes greater than 0.", "danger")
        return redirect(url_for("services_list"))
    s.name = name
    s.avg_minutes = minutes
    s.active = request.form.get("active") == "on"
    try:
        db.session.commit()
        flash(f"Service \u201c{name}\u201d updated.", "success")
    except IntegrityError:
        db.session.rollback()
        flash(f"A service named \u201c{name}\u201d already exists.", "danger")
    return redirect(url_for("services_list"))


@app.post("/staff/services/<int:service_id>/delete")
def service_delete(service_id):
    s = db.get_or_404(Service, service_id)
    if s.tickets:
        flash(f"\u201c{s.name}\u201d has tickets, so it cannot be deleted. Turn it off instead.", "danger")
        return redirect(url_for("services_list"))
    db.session.delete(s)
    db.session.commit()
    flash(f"Service \u201c{s.name}\u201d deleted.", "warning")
    return redirect(url_for("services_list"))


@app.cli.command("seed")
def seed():
    """Add the starting services and barbers if they are not there yet."""
    starting = [("Haircut", 15), ("Shave", 10), ("Haircut + shave", 25)]
    for name, minutes in starting:
        exists = db.session.scalar(db.select(Service).filter_by(name=name))
        if exists is None:
            db.session.add(Service(name=name, avg_minutes=minutes))
    for name in ["Mang Rey", "Barber 2", "Barber 3", "Barber 4"]:
        exists = db.session.scalar(db.select(Barber).filter_by(name=name))
        if exists is None:
            db.session.add(Barber(name=name))
    db.session.commit()
    print("Services and barbers are ready.")


if __name__ == "__main__":
    app.run(debug=True)
