"""
Project-to-skills table (blueprint 4.3): a kind of project -> the Agent 2 role families and ontology skills it usually
needs. These are plausible workstreams, never staffing numbers: the page shows them as "may need".

v1 reads it backwards (the role family a company hires for -> plausible projects, in the trigger's skills and why);
news triggers (A, B, D) will read it forwards later. Every skill id must exist in app.intel.ontology (tested).
"""

from __future__ import annotations

PROJECTS: list[dict] = [
    {"project": "Salesforce Revenue Cloud rollout", "families": ["salesforce"],
     "skills": ["sf_revenue_cloud", "sf_apex", "sf_lwc", "mulesoft"]},
    {"project": "ServiceNow ITOM implementation", "families": ["servicenow"],
     "skills": ["sn_discovery", "sn_service_mapping", "sn_cmdb", "sn_itom"]},
    {"project": "SAP S/4HANA migration", "families": ["sap"],
     "skills": ["sap_s4hana", "sap_abap", "sap_btp", "sap_data_migration"]},
    {"project": "Microsoft Dynamics 365 rollout", "families": ["microsoft_dynamics_power"],
     "skills": ["d365", "power_platform"]},
    {"project": "Data platform modernization", "families": ["data_engineering", "qa_testing"],
     "skills": ["etl", "spark", "snowflake", "airflow"]},
    {"project": "GenAI enterprise deployment", "families": ["data_science_ai", "software_engineering", "security"],
     "skills": ["rag", "llm", "langchain", "mlops", "python", "cybersecurity"]},
]

FAMILY_LABELS = {
    "salesforce": "Salesforce", "servicenow": "ServiceNow", "sap": "SAP",
    "microsoft_dynamics_power": "Dynamics / Power Platform", "enterprise_apps": "enterprise apps",
    "data_engineering": "data engineering", "data_science_ai": "data science / AI", "devops_cloud": "DevOps / cloud",
    "qa_testing": "QA / testing", "security": "security", "software_engineering": "software engineering",
    "it_support_infra": "IT support / infra", "tech_other": "tech",
}


def label(family: str | None) -> str:
    return FAMILY_LABELS.get(family or "", (family or "tech").replace("_", " "))


def for_family(family: str | None) -> list[dict]:
    """Plausible projects behind hiring in this role family ([] when the table has none)."""
    return [{"project": p["project"], "skills": list(p["skills"])} for p in PROJECTS if family in p["families"]]
