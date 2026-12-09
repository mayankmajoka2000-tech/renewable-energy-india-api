"""
Server-side aggregations ("v2" endpoints).

These answer the questions people usually ask of the raw tables -- which states lead, how much of the
potential is tapped, which plants emit most, where the sun and wind are best -- in one call each, so
clients do not have to page through tens of thousands of rows and aggregate themselves.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import SessionLocal, get_db
from app.models import EmissionFactorYearly, PowerUnit, REPotential, REProject, SolarWindResourceDaily, State

router = APIRouter()

# MNRE potential technologies -> project technology groups
POTENTIAL_TO_GROUP = {"Solar (Ground Mounted)": "Solar", "Solar": "Solar", "Wind": "Wind",
                      "Small Hydro": "Small Hydro", "Biomass": "Biopower", "Bagasse Cogeneration": "Biopower"}
TECH_GROUPS = ["Solar", "Wind", "Small Hydro", "Biopower"]


def _r(x, n=2):
    return None if x is None else round(float(x), n)


def _match_state(db: Session, name: str) -> State:
    s = db.query(State).filter(func.lower(State.name) == name.lower()).first() \
        or db.query(State).filter(State.name.ilike(f"%{name}%")).first()
    if not s:
        raise HTTPException(404, f"No state matching '{name}'. See GET /states")
    return s


# --------------------------------------------------------------------------- projects
@router.get("/projects/summary", tags=["Plant-level Projects"],
            summary="Installed RE capacity aggregated by state and/or technology",
            description="Sums plant-level capacity server-side. `group_by=state` ranks states, "
                        "`technology_group` gives the national mix, `state_technology` gives the full matrix.")
def projects_summary(group_by: Literal["state", "technology_group", "state_technology"] = "state",
                     state: Optional[str] = None,
                     technology_group: Optional[str] = Query(None, description="Wind, Solar, Biopower, Small Hydro"),
                     verified_only: bool = False,
                     db: Session = Depends(get_db)):
    cols = {"state": [REProject.state], "technology_group": [REProject.technology_group],
            "state_technology": [REProject.state, REProject.technology_group]}[group_by]
    q = db.query(*cols, func.count(REProject.id), func.sum(REProject.capacity_mw), func.max(REProject.capacity_mw))
    if state:
        q = q.filter(REProject.state.ilike(f"%{state}%"))
    if technology_group:
        q = q.filter(REProject.technology_group.ilike(f"%{technology_group}%"))
    if verified_only:
        q = q.filter(REProject.state_tech_verified.is_(True))
    rows = q.group_by(*cols).all()
    total = sum(r[-2] or 0 for r in rows)
    out = []
    for r in rows:
        keys = r[:len(cols)]
        item = {"state": keys[0]} if group_by == "state" else \
            {"technology_group": keys[0]} if group_by == "technology_group" else \
            {"state": keys[0], "technology_group": keys[1]}
        item.update(projects=r[-3], capacity_mw=_r(r[-2], 1), largest_plant_mw=_r(r[-1], 1),
                    share=_r((r[-2] or 0) / total, 4) if total else None)
        out.append(item)
    out.sort(key=lambda x: -(x["capacity_mw"] or 0))
    return {"group_by": group_by, "total_capacity_mw": _r(total, 1), "groups": len(out), "rows": out,
            "source": "CEA Renewable Project Monitoring Division - plant-wise RE installed capacity"}


@router.get("/export/projects.csv", tags=["Plant-level Projects"], summary="Download RE projects as CSV",
            description="Same filters as GET /projects, no row limit. Opens in Excel or Google Sheets.")
def export_projects(state: Optional[str] = None, technology_group: Optional[str] = None,
                    verified_only: bool = False, min_capacity_mw: Optional[float] = None,
                    db: Session = Depends(get_db)):
    from app.ui import to_csv_response

    q = db.query(REProject)
    if state:
        q = q.filter(REProject.state.ilike(f"%{state}%"))
    if technology_group:
        q = q.filter(REProject.technology_group.ilike(f"%{technology_group}%"))
    if verified_only:
        q = q.filter(REProject.state_tech_verified.is_(True))
    if min_capacity_mw is not None:
        q = q.filter(REProject.capacity_mw >= min_capacity_mw)
    cols = ["plant_name", "developer", "capacity_mw", "technology", "technology_group", "location_district",
            "state", "commissioning_date_raw", "state_tech_verified", "source_url"]
    rows = [{c: getattr(p, c, None) for c in cols} for p in q.order_by(REProject.capacity_mw.desc()).all()]
    return to_csv_response(rows, "india-re-projects.csv")


# --------------------------------------------------------------------------- potential
@router.get("/potential/gap", tags=["Capacity & Potential"],
            summary="How much of each state's RE potential is already built",
            description="Compares MNRE assessed potential (solar, wind, small hydro, bio) with installed "
                        "plant-level capacity. Large hydro is excluded because the project list does not cover it.")
def potential_gap(technology_group: Optional[str] = Query(None, description="Solar, Wind, Small Hydro, Biopower"),
                  db: Session = Depends(get_db)):
    pot: dict[str, float] = {}
    for p in db.query(REPotential).all():
        g = POTENTIAL_TO_GROUP.get(p.technology)
        if g and (not technology_group or g.lower() == technology_group.lower()):
            pot[p.state] = pot.get(p.state, 0) + (p.potential_mw or 0)
    q = db.query(REProject.state, func.sum(REProject.capacity_mw))
    if technology_group:
        q = q.filter(REProject.technology_group.ilike(technology_group))
    inst = {s: v or 0 for s, v in q.group_by(REProject.state).all()}
    rows = [{"state": s, "potential_mw": _r(p, 0), "installed_mw": _r(inst.get(s, 0), 1),
             "tapped_pct": _r(inst.get(s, 0) / p * 100, 2) if p else None,
             "untapped_mw": _r(p - inst.get(s, 0), 0)} for s, p in pot.items() if p]
    rows.sort(key=lambda r: -r["potential_mw"])
    tp, ti = sum(pot.values()), sum(inst.get(s, 0) for s in pot)
    return {"technology_group": technology_group or "All (solar, wind, small hydro, bio)",
            "total_potential_mw": _r(tp, 0), "total_installed_mw": _r(ti, 1),
            "tapped_pct": _r(ti / tp * 100, 2) if tp else None, "states": rows,
            "sources": ["MNRE Renewable Energy Statistics 2024-25, Table 7.1",
                        "CEA plant-wise RE installed capacity"]}


# --------------------------------------------------------------------------- resource
@lru_cache(maxsize=1)
def _resource_ranking() -> list[dict]:
    db = SessionLocal()
    try:
        rows = db.query(SolarWindResourceDaily.state, func.avg(SolarWindResourceDaily.ghi_kwh_m2_day),
                        func.avg(SolarWindResourceDaily.wind_speed_10m_ms),
                        func.avg(SolarWindResourceDaily.temperature_2m_c),
                        func.count(SolarWindResourceDaily.id),
                        func.min(SolarWindResourceDaily.date), func.max(SolarWindResourceDaily.date)) \
            .group_by(SolarWindResourceDaily.state).all()
    finally:
        db.close()
    return [{"state": s, "avg_ghi_kwh_m2_day": _r(g, 3), "avg_wind_speed_10m_ms": _r(w, 3),
             "avg_temperature_c": _r(t, 2), "days": n, "from": str(a), "to": str(b)}
            for s, g, w, t, n, a, b in rows]


@router.get("/resource/solar-wind/ranking", tags=["Solar & Wind Resource"],
            summary="Every state ranked by average solar irradiance or wind speed",
            description="One call instead of one /average call per state. Averages all daily NASA POWER "
                        "records since 2010 at each state's anchor point. Cached in memory after the first call.")
def resource_ranking(metric: Literal["ghi", "wind", "temperature"] = "ghi"):
    key = {"ghi": "avg_ghi_kwh_m2_day", "wind": "avg_wind_speed_10m_ms", "temperature": "avg_temperature_c"}[metric]
    rows = sorted(_resource_ranking(), key=lambda r: -(r[key] or 0))
    return {"metric": metric, "unit": {"ghi": "kWh/m²/day", "wind": "m/s at 10 m", "temperature": "°C at 2 m"}[metric],
            "states": [{"rank": i + 1, **r} for i, r in enumerate(rows)],
            "source": "NASA POWER (MERRA-2 / SYN1DEG satellite reanalysis)"}


# --------------------------------------------------------------------------- emissions
def _latest_version(db: Session, financial_year: Optional[str]) -> tuple[str, str]:
    """Newest CEA database edition whose own reporting year has unit-level rows loaded."""
    q = db.query(EmissionFactorYearly.database_version, EmissionFactorYearly.financial_year)
    if financial_year:
        q = q.filter(EmissionFactorYearly.financial_year == financial_year)
    for ver, fy in q.order_by(EmissionFactorYearly.financial_year.desc()).all():
        if db.query(PowerUnit.id).filter(PowerUnit.database_version == f"{ver}::{fy}").first():
            return ver, fy
    raise HTTPException(404, f"No unit-level CEA data for FY '{financial_year or 'latest'}'. "
                             "See GET /emissions/grid-factor for the years covered")


def _plants(db: Session, ver: str, fy: str) -> list[dict]:
    """Plant-level rows for one CEA edition. The database stores a plant total (unit_no 0) followed by its
    units; use the total when present and sum the units otherwise, so nothing is double counted."""
    plants: dict[tuple, dict] = {}
    for u in db.query(PowerUnit).filter(PowerUnit.database_version == f"{ver}::{fy}").all():
        k = (u.plant_name, u.state)
        p = plants.setdefault(k, {"plant_name": u.plant_name, "state": u.state, "fuel": u.fuel1 or u.plant_type,
                                  "plant_type": u.plant_type, "owner": u.system_owner, "sector": u.sector,
                                  "total": None, "units": [0.0, 0.0, 0.0], "n_units": 0})
        vals = [u.capacity_mw or 0, u.net_generation_mu or 0, u.co2_tons_total or 0]
        if u.unit_no == 0:
            p["total"] = vals
        else:
            p["units"] = [a + b for a, b in zip(p["units"], vals)]
            p["n_units"] += 1
    out = []
    for p in plants.values():
        cap, gen, co2 = p.pop("total") or p["units"]
        p.pop("units")
        out.append({**p, "capacity_mw": cap, "net_generation_mu": gen, "co2_tons": co2})
    return out


@router.get("/emissions/top-plants", tags=["Emissions & Carbon"],
            summary="Largest CO2-emitting power plants in a year",
            description="Plant-level totals from the CEA CO2 Baseline Database. Defaults to the latest "
                        "financial year with unit-level data.")
def top_plants(financial_year: Optional[str] = Query(None, description="e.g. 2019-20; default latest"),
               state: Optional[str] = None, fuel: Optional[str] = Query(None, description="COAL, GAS, LIGN, ..."),
               limit: int = Query(10, ge=1, le=200), db: Session = Depends(get_db)):
    ver, fy = _latest_version(db, financial_year)
    rows = [p for p in _plants(db, ver, fy) if p["co2_tons"] > 0
            and (not state or state.lower() in (p["state"] or "").lower())
            and (not fuel or (p["fuel"] or "").lower() == fuel.lower())]
    rows.sort(key=lambda p: -p["co2_tons"])
    return {"financial_year": fy, "database_version": ver, "count": min(limit, len(rows)), "plants": [
        {"rank": i + 1, "plant_name": p["plant_name"], "state": p["state"], "fuel": p["fuel"], "owner": p["owner"],
         "sector": p["sector"], "capacity_mw": _r(p["capacity_mw"], 0), "net_generation_mu": _r(p["net_generation_mu"], 1),
         "co2_mt": _r(p["co2_tons"] / 1e6, 3),
         "intensity_t_per_mwh": _r(p["co2_tons"] / (p["net_generation_mu"] * 1000), 3) if p["net_generation_mu"] else None}
        for i, p in enumerate(rows[:limit])],
        "source": "CEA CO2 Baseline Database for the Indian Power Sector"}


@router.get("/emissions/by-fuel", tags=["Emissions & Carbon"], summary="Power-sector CO2 and generation by fuel",
            description="Plant-level totals for one financial year (default latest), with each fuel's share of "
                        "CO2 and its average emission intensity. Hydro and nuclear show zero CO2.")
def by_fuel(financial_year: Optional[str] = Query(None, description="e.g. 2019-20; default latest"),
            db: Session = Depends(get_db)):
    ver, fy = _latest_version(db, financial_year)
    agg: dict[str, list] = {}
    for p in _plants(db, ver, fy):
        a = agg.setdefault(p["fuel"] or "OTHER", [0, 0.0, 0.0, 0.0])
        a[0] += 1
        a[1] += p["capacity_mw"]
        a[2] += p["net_generation_mu"]
        a[3] += p["co2_tons"]
    tco2 = sum(v[3] for v in agg.values())
    tgen = sum(v[2] for v in agg.values())
    out = [{"fuel": f, "plants": n, "capacity_mw": _r(c, 0), "net_generation_mu": _r(g, 0),
            "generation_share": _r(g / tgen, 4) if tgen else None,
            "co2_mt": _r(t / 1e6, 2), "co2_share": _r(t / tco2, 4) if tco2 else None,
            "intensity_t_per_mwh": _r(t / (g * 1000), 3) if g else None} for f, (n, c, g, t) in agg.items()]
    out.sort(key=lambda r: (-(r["co2_mt"] or 0), -(r["net_generation_mu"] or 0)))
    return {"financial_year": fy, "database_version": ver, "total_co2_mt": _r(tco2 / 1e6, 2),
            "total_generation_mu": _r(tgen, 0),
            "grid_average_t_per_mwh": _r(tco2 / (tgen * 1000), 3) if tgen else None, "fuels": out,
            "source": "CEA CO2 Baseline Database for the Indian Power Sector"}


# --------------------------------------------------------------------------- state profile
@router.get("/states/{name}/profile", tags=["States"], summary="One-call profile of a state's renewable sector",
            description="Installed RE projects by technology, MNRE potential and the share tapped, solar/wind "
                        "resource, largest plants and the state's rank. Accepts partial names, e.g. `rajasthan`.")
def state_profile(name: str, db: Session = Depends(get_db)):
    s = _match_state(db, name)
    tech = db.query(REProject.technology_group, func.count(REProject.id), func.sum(REProject.capacity_mw)) \
        .filter(REProject.state == s.name).group_by(REProject.technology_group).all()
    installed = sum(t[2] or 0 for t in tech)
    pots = db.query(REPotential).filter(REPotential.state == s.name).all()
    pot_by: dict[str, float] = {}
    for p in pots:
        g = POTENTIAL_TO_GROUP.get(p.technology)
        if g:
            pot_by[g] = pot_by.get(g, 0) + (p.potential_mw or 0)
    totals = db.query(REProject.state, func.sum(REProject.capacity_mw)).group_by(REProject.state) \
        .order_by(func.sum(REProject.capacity_mw).desc()).all()
    rank = next((i + 1 for i, (n, _) in enumerate(totals) if n == s.name), None)
    res = next((r for r in _resource_ranking() if r["state"] == s.name), None)
    top = db.query(REProject).filter(REProject.state == s.name).order_by(REProject.capacity_mw.desc()).limit(5).all()
    tp = sum(pot_by.values())
    return {
        "state": s.name, "region": s.region, "latitude": s.latitude, "longitude": s.longitude,
        "installed": {"capacity_mw": _r(installed, 1), "projects": sum(t[1] for t in tech),
                      "national_rank": rank, "of_states": len(totals),
                      "by_technology": sorted([{"technology_group": g, "projects": n, "capacity_mw": _r(c, 1)}
                                               for g, n, c in tech], key=lambda x: -(x["capacity_mw"] or 0))},
        "potential": {"total_mw": _r(tp, 0), "tapped_pct": _r(installed / tp * 100, 2) if tp else None,
                      "by_technology": [{"technology_group": g, "potential_mw": _r(v, 0),
                                         "installed_mw": _r(next((t[2] for t in tech if t[0] == g), 0) or 0, 1)}
                                        for g, v in sorted(pot_by.items(), key=lambda kv: -kv[1])],
                      "large_hydro_mw": _r(sum(p.potential_mw or 0 for p in pots if p.technology == "Large Hydro"), 0)},
        "resource": res,
        "largest_plants": [{"plant_name": p.plant_name, "technology_group": p.technology_group,
                            "capacity_mw": p.capacity_mw, "district": p.location_district} for p in top],
    }
