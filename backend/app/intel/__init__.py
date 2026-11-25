"""
Agent 02: Job Intelligence. Turns every stored job into a structured, evidence-backed Job Intelligence Object
(table job_intel). Reads the jobs table, never writes to it; nothing here runs inside the fetch or the scheduler.

  clean.py     JD cleaning (HTML, EEO, benefits)
  ontology.py  technology ontology v1 + skill match levels
  rules.py     rule-based extraction with evidence quotes
  store.py     job_intel table read / write
  cli.py       python -m app.intel.cli
"""
