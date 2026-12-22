from functools import lru_cache

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from sqlalchemy import func

from app.database import SessionLocal, init_db
from app.rate_limit import RateLimitMiddleware
from app.routers import states, emissions, capacity, resource, stats, projects, insights
from app.ui import TimingCacheMiddleware, landing_page, mount_docs, wants_html

VERSION = "2.0.0"
DASHBOARD_URL = "https://mayankmajoka2000-tech.github.io/renewable-energy-india-api/"
GITHUB_URL = "https://github.com/mayankmajoka2000-tech/renewable-energy-india-api"

app = FastAPI(
    title="India Renewable Energy & Sustainable Finance API",
    description=(
        "Structured access to India's renewable energy sector: plant/unit-wise "
        "generation and CO2 emissions (CEA CO2 Baseline Database), state-wise "
        "renewable capacity and potential (CEA/MNRE), and daily satellite-derived "
        "solar/wind resource data (NASA POWER) used in project bankability studies. "
        "Every record carries its original source and source URL for citation.\n\n"
        f"**Live dashboard:** {DASHBOARD_URL}"
    ),
    version=VERSION,
    docs_url=None, redoc_url=None,
    contact={"name": "Mayank Majoka", "url": GITHUB_URL, "email": "mayankmajoka2000@gmail.com"},
    license_info={"name": "Open data · cite the original source of each record"},
    openapi_tags=[
        {"name": "States", "description": "State reference list and one-call state profiles."},
        {"name": "Plant-level Projects", "description": "18,000+ RE plants (CEA), aggregations and CSV export."},
        {"name": "Capacity & Potential", "description": "CEA monthly state series and MNRE assessed potential."},
        {"name": "Emissions & Carbon", "description": "CEA CO2 Baseline: unit-level emissions, grid factors, avoided CO2."},
        {"name": "Solar & Wind Resource", "description": "NASA POWER daily irradiance, wind and temperature."},
        {"name": "Stats", "description": "Row counts and sources for every table."},
        {"name": "System", "description": "Service status."},
    ],
)

app.add_middleware(RateLimitMiddleware)
app.add_middleware(TimingCacheMiddleware)
app.add_middleware(GZipMiddleware, minimum_size=800)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # public read-only open-data API, no credentials involved
    allow_methods=["GET"],
    allow_headers=["*"],
    expose_headers=["X-Response-Time", "X-RateLimit-Remaining"],
)
mount_docs(app)


@app.on_event("startup")
def on_startup():
    init_db()


@lru_cache(maxsize=1)
def _headline() -> dict:
    from app.models import AvoidedEmission, REPotential, REProject, SolarWindResourceDaily

    db = SessionLocal()
    try:
        n, mw = db.query(func.count(REProject.id), func.sum(REProject.capacity_mw)).one()
        pot = db.query(func.sum(REPotential.potential_mw)).filter(REPotential.technology != "Large Hydro").scalar()
        av = db.query(AvoidedEmission).order_by(AvoidedEmission.financial_year.desc()).first()
        days = db.query(func.count(SolarWindResourceDaily.id)).scalar()
        return {"projects": n or 0, "installed_mw": mw or 0, "potential_mw": pot or 0,
                "avoided_mt": (av.co2_avoided_tons / 1e6) if av else None, "avoided_fy": av.financial_year if av else "",
                "resource_days": days or 0}
    finally:
        db.close()


@app.get("/", tags=["System"], summary="Service status",
         description="JSON for API clients. Browsers get a landing page instead; add ?format=json to force JSON.")
def root(request: Request):
    if wants_html(request):
        h = _headline()
        return landing_page(
            app, request, name="India Renewable Energy API", icon="☀",
            tagline=("18,000+ renewable plants, state-wise potential, power-plant CO₂ emissions, grid emission "
                     "factors and 16 years of satellite solar and wind data for every Indian state. "
                     "Open, sourced and ready for feasibility studies and climate finance."),
            accent="#d28e05", accent2="#e76624",
            stats=[("RE plants", f"{h['projects']:,}", "CEA plant-wise list"),
                   ("Installed RE", f"{h['installed_mw'] / 1000:,.1f} GW", "solar, wind, small hydro, bio"),
                   ("RE potential", f"{h['potential_mw'] / 1000:,.0f} GW", "MNRE assessment, ex. large hydro"),
                   ("CO₂ avoided", f"{h['avoided_mt']:,.0f} Mt" if h["avoided_mt"] else "—", f"FY {h['avoided_fy']}"),
                   ("Resource records", f"{h['resource_days']:,}", "NASA POWER daily, 34 states")],
            examples={"/states/{name}/profile": "/states/rajasthan/profile",
                      "/projects": "/projects?limit=5&technology_group=Solar",
                      "/capacity": "/capacity?state=Gujarat&limit=12",
                      "/emissions/units": "/emissions/units?limit=5",
                      "/resource/solar-wind": "/resource/solar-wind?state=Rajasthan&limit=7",
                      "/resource/solar-wind/average": "/resource/solar-wind/average?state=Gujarat",
                      "/export/projects.csv": "/export/projects.csv?state=Karnataka&min_capacity_mw=100",
                      "/emissions/top-plants": "/emissions/top-plants?limit=5"},
            links={"Open live dashboard ↗": DASHBOARD_URL, "Interactive docs": "/docs",
                   "API reference": "/redoc", "GitHub ↗": GITHUB_URL},
            sources=["Central Electricity Authority (CEA): CO₂ Baseline Database, plant-wise RE installed capacity, "
                     "RE state-wise monthly series",
                     "Ministry of New and Renewable Energy (MNRE): Renewable Energy Statistics 2024-25, Table 7.1",
                     "NASA POWER: daily GHI, 10 m wind speed and 2 m temperature (MERRA-2 / SYN1DEG)",
                     "Derived: CO₂ avoided = RE generation × grid combined-margin emission factor"],
            snippet_path="/states/rajasthan/profile")
    return {
        "name": "India Renewable Energy & Sustainable Finance API",
        "version": VERSION, "status": "operational",
        "docs": "/docs", "summary": "/stats/summary", "dashboard": DASHBOARD_URL,
        "endpoints": sorted({r.path for r in app.routes if getattr(r, "include_in_schema", False)} - {"/"}),
    }


@app.get("/health", tags=["System"], summary="Health check")
def health():
    return {"status": "healthy", "version": VERSION}


app.include_router(insights.router)  # before the others so /projects/summary etc. are matched first
app.include_router(states.router)
app.include_router(emissions.router)
app.include_router(capacity.router)
app.include_router(resource.router)
app.include_router(stats.router)
app.include_router(projects.router)
