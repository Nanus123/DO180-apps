"""Profiles, login, personal facts, export and household linking."""
import json
from datetime import date

from fastapi import APIRouter, Cookie, Depends, HTTPException, Response
from pydantic import BaseModel

from .. import auth, db, demo, services
from ..advice import pension

router = APIRouter(prefix="/api")
FACT_KEYS = {
    "birth_year", "civil_status", "partner_id", "household_share", "religion", "employment", "workload",
    "hours_per_week", "has_pension_fund", "commute_cost", "meals", "children", "family_tariff", "owns_home",
    "risk_profile", "horizon_years", "retirement_age", "replacement_target", "pk_interest", "conversion_rate",
    "return_3a", "ahv_years", "p3a_gap", "health_premium_month", "health_franchise", "expected_health_costs",
    "franchise_premiums", "goals", "notes", "model", "think",
}


class Credentials(BaseModel):
    name: str
    password: str


class Login(BaseModel):
    profile_id: int
    password: str


class PasswordChange(BaseModel):
    current: str
    new: str


class Confirm(BaseModel):
    password: str


def _cookie(response: Response, profile_id: int) -> None:
    response.set_cookie(auth.COOKIE, auth.start_session(profile_id), httponly=True, samesite="strict",
                        max_age=auth.SESSION_SECONDS, path="/")


@router.get("/profiles")
def profiles():
    with db.session() as conn:
        return [dict(r) for r in conn.execute("SELECT id, name FROM profiles ORDER BY name")]


@router.post("/profiles")
def create(body: Credentials, response: Response):
    profile_id = auth.create_profile(body.name, body.password)
    _cookie(response, profile_id)
    return {"id": profile_id}


@router.post("/login")
def login(body: Login, response: Response):
    if not auth.verify(body.profile_id, body.password):
        raise HTTPException(401, "Wrong password.")
    _cookie(response, body.profile_id)
    return {"id": body.profile_id}


@router.post("/logout")
def logout(response: Response, fc_session: str | None = Cookie(default=None)):
    if fc_session:
        auth.end_session(fc_session)
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


@router.get("/me")
def me(pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        name = conn.execute("SELECT name FROM profiles WHERE id = ?", (pid,)).fetchone()["name"]
        return {"id": pid, "name": name, "facts": db.facts(conn, pid),
                "household_partner": services.household_partner(conn, pid)}


@router.put("/me/facts")
def update_facts(body: dict, pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        facts = db.facts(conn, pid)
        for key, value in body.items():
            if key not in FACT_KEYS:
                continue
            if value is None or value == "":
                facts.pop(key, None)
            else:
                facts[key] = value
        try:
            _validate(facts)
        except (ValueError, TypeError, AttributeError) as exc:
            raise HTTPException(400, f"Invalid value: {exc}") from exc
        db.save_facts(conn, pid, facts)
        return facts


def _validate(facts: dict) -> None:
    for key in ("birth_year", "commute_cost", "hours_per_week", "horizon_years", "retirement_age",
                "replacement_target", "pk_interest", "conversion_rate", "return_3a", "ahv_years", "p3a_gap",
                "health_premium_month", "health_franchise", "expected_health_costs", "partner_id", "workload"):
        if key in facts:
            facts[key] = float(facts[key]) if "." in str(facts[key]) else int(facts[key])
    if "birth_year" in facts and not 1900 < facts["birth_year"] <= date.today().year:
        raise ValueError("Year of birth must be a year such as 1985.")
    for key in pension.ASSUMPTIONS:
        if key in facts:
            value = pension.assumption(key, facts[key])
            facts[key] = int(value) if key == "retirement_age" else value
    for child in facts.get("children") or []:
        child["birth_year"] = int(child["birth_year"])
        child["share"] = float(child.get("share") or 1)
        child["childcare_cost"] = float(child.get("childcare_cost") or 0)


@router.post("/me/password")
def change_password(body: PasswordChange, pid: int = Depends(auth.current_profile)):
    if not auth.verify(pid, body.current):
        raise HTTPException(401, "Current password is wrong.")
    if len(body.new) < 6:
        raise HTTPException(400, "New password needs at least 6 characters.")
    import secrets

    salt = secrets.token_bytes(16)
    with db.session() as conn:
        conn.execute("UPDATE profiles SET pw_hash = ?, pw_salt = ? WHERE id = ?",
                     (auth.hash_password(body.new, salt), salt, pid))
        conn.execute("DELETE FROM sessions WHERE profile_id = ?", (pid,))
    return {"ok": True}


@router.get("/me/export")
def export(pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        data = {"facts": db.facts(conn, pid), **{t: db.rows(conn, t, pid) for t in db.RECORD_TABLES},
                "chat": [dict(r) for r in conn.execute(
                    "SELECT role, content, created_at FROM chat_messages WHERE profile_id = ?", (pid,))]}
    return Response(json.dumps(data, indent=2, ensure_ascii=False), media_type="application/json",
                    headers={"Content-Disposition": "attachment; filename=finanz-cockpit-export.json"})


@router.post("/me/delete")
def delete_profile(body: Confirm, response: Response, pid: int = Depends(auth.current_profile)):
    if not auth.verify(pid, body.password):
        raise HTTPException(401, "Wrong password.")
    from pathlib import Path

    with db.session() as conn:
        paths = [r["path"] for r in conn.execute("SELECT path FROM documents WHERE profile_id = ?", (pid,))]
        conn.execute("DELETE FROM doc_chunks WHERE profile_id = ?", (pid,))
        conn.execute("DELETE FROM profiles WHERE id = ?", (pid,))
    for path in paths:
        Path(path).unlink(missing_ok=True)
    response.delete_cookie(auth.COOKIE)
    return {"ok": True}


@router.post("/demo")
def load_demo(pid: int = Depends(auth.current_profile)):
    demo.load(pid)
    return {"ok": True}


@router.delete("/demo")
def remove_demo(pid: int = Depends(auth.current_profile)):
    with db.session() as conn:
        demo.remove_in(conn, pid)
    return {"ok": True}
